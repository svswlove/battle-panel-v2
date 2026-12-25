// app/plugins/agent_arena/frontend/spectate_overlay_view.js · 全站 AI 伴飞顶栏进度导播条 × 独立分体桌宠样式（零裸色、z-index<=200）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderPixelAvatarSvg } from './pixel_avatar.js?v=0.9.2';
import { renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.2';
import { renderSpectateFightersHtml } from './spectate_fighters.js?v=0.9.2';
import { bubbleKey } from './spectate_multi_bubbles.js?v=0.9.2';

export const SPECTATE_LAYER_ID = 'aa-spectate-layer';
export const SPECTATE_STYLE_ID = 'aa-spectate-overlay-css';
export const SPECTATE_HUD_MID_ID = 'aa-sp-hud-mid';
export const SPECTATE_SS_KEY = 'v2.aa.spectateSession';
export const MAX_BUBBLES = 3;

const PACE_ORDER = ['slow', 'normal', 'fast'];
const PACE_META = {
  slow: ['🐢 慢速', '单步限幅 15m，每步留足 3.2s 观战时间（点击切换倍速）'],
  normal: ['▶ 标准', '单步限幅 20m，每步 1.8s 顺畅推进（点击切换倍速）'],
  fast: ['⚡ 全速', '单步上限放宽至 60m，0.35s 快速推进战役（点击切换倍速）'],
};

export function nextSpectatePace(cur) {
  const i = PACE_ORDER.indexOf(String(cur || 'normal'));
  return PACE_ORDER[(i + 1) % PACE_ORDER.length];
}

export function computeTradingProgressPct(asOfTime, revealed = false) {
  if (revealed) return 100;
  const digits = String(asOfTime || '08:30').replace(/\D/g, '');
  const hhmm = digits.length >= 4 ? Number(digits.slice(0, 4)) : 830;
  const h = Math.floor(hhmm / 100);
  const m = hhmm % 100;
  const mins = h * 60 + m;
  if (mins >= 900) return 100;
  if (mins <= 555) return 0;
  if (mins < 570) return Math.max(1, Math.round(((mins - 555) / 15) * 4));
  let tradeIdx = 0;
  if (mins <= 690) tradeIdx = mins - 570;
  else if (mins <= 780) tradeIdx = 120;
  else tradeIdx = 120 + (mins - 780);
  return Math.min(100, Math.max(4, 4 + Math.round((tradeIdx / 240) * 96)));
}

export const SPECTATE_CSS = `
html[data-aa-spectate="1"] .sim-hud:not([hidden]){flex-wrap:nowrap;height:44px;min-height:44px;max-height:44px;box-sizing:border-box;padding:0 12px;gap:8px;overflow:hidden}
html[data-aa-spectate="1"] .sim-hud .sim-hud-steps,html[data-aa-spectate="1"] .sim-hud .sim-hud-flow{display:none}
html[data-aa-spectate="1"] .sim-hud .sim-hud-meta{flex:0 1 auto;min-width:0;flex-wrap:nowrap;gap:6px;overflow:hidden;white-space:nowrap}
html[data-aa-spectate="1"] .sim-hud .sim-hud-right{flex:0 0 auto;flex-wrap:nowrap;gap:6px;margin-left:0;white-space:nowrap}
html[data-aa-spectate="1"] .sim-hud .sim-hud-badge{background:var(--accent-solid);color:var(--accent-on);flex:0 0 auto;white-space:nowrap;letter-spacing:0.02em;max-width:118px;overflow:hidden;text-overflow:ellipsis}
html[data-aa-spectate="1"] .sim-hud .sim-hud-tier{max-width:clamp(76px,10vw,164px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:0 1 auto}
html[data-aa-spectate="1"] .sim-hud .sim-hud-clock{flex:0 0 auto;font-variant-numeric:tabular-nums}
.aa-sp-hud-mid{display:inline-flex;align-items:center;justify-content:center;gap:6px;flex:1 1 auto;min-width:0;height:100%;padding:0 4px;flex-wrap:nowrap;white-space:nowrap;overflow:hidden}
.aa-sp-hud-playgrp{display:inline-flex;align-items:center;gap:4px;padding:2px 5px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 84%,var(--bg));border:1px solid var(--line);flex:0 0 auto}
.aa-sp-hud-mid.is-paused .aa-sp-hud-playgrp{border-color:color-mix(in srgb,var(--warn) 72%,var(--line))}
.aa-sp-prog{display:inline-flex;align-items:center;gap:6px;padding:2px 8px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 86%,var(--bg));border:1px solid color-mix(in srgb,var(--accent) 34%,var(--line));min-width:0;flex:0 1 auto;white-space:nowrap}
.aa-sp-day{font-family:var(--font-mono);font-size:0.68rem;font-weight:700;color:var(--accent-ink);white-space:nowrap;font-variant-numeric:tabular-nums}
.aa-sp-hm-edge{font-family:var(--font-mono);font-size:0.63rem;color:var(--dim);white-space:nowrap;font-variant-numeric:tabular-nums}
.aa-sp-hm-slot{display:inline-flex;align-items:center;justify-content:center;gap:3px;box-sizing:border-box;width:calc(12.6ch + 16px);flex:0 0 calc(12.6ch + 16px);padding:1px 6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--bg) 52%,var(--card));border:1px solid var(--line-soft);font-family:var(--font-mono);font-variant-numeric:tabular-nums;white-space:nowrap;overflow:hidden}
.aa-sp-hm-slot.is-evo{background:var(--up-bg);border-color:color-mix(in srgb,var(--up) 42%,transparent)}
.aa-sp-hm-cur{font-family:var(--font-mono);font-size:0.7rem;font-weight:700;color:var(--fg-strong);white-space:nowrap;font-variant-numeric:tabular-nums}
.aa-sp-track{position:relative;width:clamp(88px,13vw,196px);height:6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--line) 72%,var(--bg));overflow:visible;flex:0 1 auto}
.aa-sp-track-fill{position:absolute;left:0;top:0;bottom:0;border-radius:var(--radius-pill);background:linear-gradient(90deg,var(--accent-solid),var(--up-solid));transition:width var(--fx-fast) var(--ease-standard)}
.aa-sp-track-mid{position:absolute;left:52%;top:-2px;bottom:-2px;width:1.5px;background:color-mix(in srgb,var(--fg) 30%,transparent)}
.aa-sp-track-dot{position:absolute;top:50%;width:10px;height:10px;margin-left:-5px;margin-top:-5px;border-radius:50%;background:var(--card);border:2px solid var(--accent-solid);box-shadow:var(--shadow-pop);transition:left var(--fx-fast) var(--ease-standard)}
.aa-sp-layer{position:fixed;top:calc(var(--sim-hud-h,44px) + 8px);right:16px;z-index:198;width:min(388px,calc(100vw - 32px));display:flex;flex-direction:column;align-items:stretch;gap:7px;pointer-events:none;font-family:var(--font-ui);color:var(--fg)}
.aa-sp-layer[hidden],.aa-sp-feed[hidden],.aa-sp-menu[hidden],.aa-sp-fighters-layer[hidden],.aa-sp-pop[hidden],.aa-sp-hold-slot[hidden]{display:none}
.aa-sp-pop{pointer-events:auto;display:flex;flex-direction:column;gap:6px;font-size:0.74rem}
.aa-sp-bubbles{display:flex;flex-direction:column;gap:6px;pointer-events:none}
@keyframes aaSpPopIn{from{opacity:0;transform:translateY(-6px) scale(.98)}to{opacity:1;transform:none}}
@keyframes aaSpPulse{0%{transform:scale(.95);opacity:.9}70%{transform:scale(1.9);opacity:0}100%{transform:scale(2.1);opacity:0}}
@keyframes aaSpPetFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-2px)}}
@keyframes aaSpPetRun{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
.aa-sp-bub{pointer-events:auto;padding:9px 11px;border-radius:var(--radius-md);background:var(--card);border:1px solid color-mix(in srgb,var(--accent) 55%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--accent-solid);display:flex;flex-direction:column;gap:4px;font-size:0.74rem;transition:border-color var(--fx-fast) var(--ease-standard),box-shadow var(--fx-fast) var(--ease-standard)}
.aa-sp-bub.is-enter{animation:aaSpPopIn var(--fx-base) var(--ease-out)}
.aa-sp-bub.is-updated{border-color:var(--accent-solid);box-shadow:var(--shadow-pop),var(--card-hairline),inset 5px 0 0 var(--accent-solid)}
.aa-sp-bub.is-up{border-color:color-mix(in srgb,var(--up) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--up-solid)}
.aa-sp-bub.is-up.is-updated{border-color:var(--up-solid);box-shadow:var(--shadow-pop),var(--card-hairline),inset 5px 0 0 var(--up-solid)}
.aa-sp-bub.is-down{border-color:color-mix(in srgb,var(--down) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--down-solid)}
.aa-sp-bub.is-down.is-updated{border-color:var(--down-solid);box-shadow:var(--shadow-pop),var(--card-hairline),inset 5px 0 0 var(--down-solid)}
.aa-sp-bub.is-warn{border-color:color-mix(in srgb,var(--warn) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--warn)}
.aa-sp-bub.is-warn.is-updated{border-color:var(--warn);box-shadow:var(--shadow-pop),var(--card-hairline),inset 5px 0 0 var(--warn)}
.aa-sp-bub-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-sp-bub-pet{display:inline-flex;align-items:center;gap:4px;padding:1px 6px 1px 2px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 86%,var(--bg));border:1px solid var(--line-soft);font-size:0.65rem;font-weight:600;color:var(--fg);white-space:nowrap;flex:0 0 auto;max-width:98px}
.aa-sp-bub-pet .aa-pet-av-img,.aa-sp-bub-pet .aa-pet-av-px{width:18px;height:18px;border-radius:50%;object-fit:cover;flex:0 0 auto;background:var(--card)}
.aa-sp-bub-pname{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-sp-bub-kind{font-weight:700;color:var(--fg-strong)}
.aa-sp-bub.is-up .aa-sp-bub-kind{color:var(--up-ink)}
.aa-sp-bub.is-down .aa-sp-bub-kind{color:var(--down-ink)}
.aa-sp-bub.is-warn .aa-sp-bub-kind{color:var(--warn-ink)}
.aa-sp-bub-fill{font-family:var(--font-mono);font-size:0.67rem;font-weight:700;color:var(--fg-strong);font-variant-numeric:tabular-nums}
.aa-sp-bub.is-up .aa-sp-bub-fill{color:var(--up-ink)}
.aa-sp-bub.is-down .aa-sp-bub-fill{color:var(--down-ink)}
.aa-sp-bub-tm{margin-left:auto;font-family:var(--font-mono);font-size:0.66rem;color:var(--dim);font-variant-numeric:tabular-nums}
.aa-sp-bub-x{border:0;background:transparent;color:var(--dim);cursor:pointer;padding:0 4px;font-size:0.74rem;line-height:1;border-radius:var(--radius-sm);transition:color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-bub-x:hover{color:var(--fg-strong)}
.aa-sp-bub-thought{color:var(--fg-strong);line-height:1.45;font-weight:500}
.aa-sp-bub-det{color:var(--dim);font-size:0.7rem;line-height:1.4}
.aa-sp-bub-more{align-self:flex-start;border:1px solid var(--line-soft);background:color-mix(in srgb,var(--card2) 86%,var(--bg));color:var(--dim);border-radius:var(--radius-pill);padding:1px 8px;font:inherit;font-size:0.64rem;font-weight:600;cursor:pointer;transition:color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-sp-bub-more:hover{color:var(--fg-strong);border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 45%,var(--card2))}
.aa-sp-bub-hist{display:flex;flex-direction:column;gap:3px;padding-top:4px;border-top:1px dashed var(--line-soft)}
.aa-sp-bub-hrow{display:flex;align-items:baseline;gap:5px;font-size:0.66rem;color:var(--dim);line-height:1.35;min-width:0}
.aa-sp-bub-hrow b{color:var(--fg);font-weight:600;white-space:nowrap}
.aa-sp-bub-htxt{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-sp-fighters-layer{position:fixed;inset:0;z-index:196;pointer-events:none;overflow:visible;font-family:var(--font-ui);color:var(--fg);transition:opacity var(--fx-fast) var(--ease-standard)}
.aa-sp-fighters-layer.is-alt-peek{opacity:0.24}
.aa-sp-fighters-layer.is-alt-peek,.aa-sp-fighters-layer.is-alt-peek *{pointer-events:none}
.aa-sp-pet-unit{position:fixed;z-index:196;display:inline-flex;flex-direction:column;align-items:center;gap:2px;max-width:184px;pointer-events:auto;touch-action:none;user-select:none;cursor:grab}
.aa-sp-pet-unit.is-cur{z-index:197}
.aa-sp-pet-unit.is-hold-open{z-index:198}
.aa-sp-pet-unit.is-dragging{z-index:199;cursor:grabbing}
.aa-sp-pet-unit.is-dragging .aa-sp-fighter{transform:scale(1.04)}
.aa-sp-overhead-slot{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);margin-bottom:4px;display:flex;flex-direction:column;align-items:center;gap:4px;min-width:168px;max-width:clamp(220px,20vw,268px);width:max-content;pointer-events:none}
.aa-sp-body-slot{display:flex;flex-direction:column;align-items:center}
.aa-sp-overhead{pointer-events:auto;position:relative;box-sizing:border-box;min-width:168px;max-width:clamp(220px,20vw,268px);padding:5px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,var(--bg));border:1.5px solid color-mix(in srgb,var(--accent) 62%,var(--line));box-shadow:var(--shadow-pop);color:var(--fg-strong);font-size:0.72rem;line-height:1.38;text-align:center;word-break:break-word}
.aa-sp-overhead::after{content:'';position:absolute;left:50%;bottom:-5px;width:8px;height:8px;margin-left:-4px;background:color-mix(in srgb,var(--card) 96%,var(--bg));border-right:1.5px solid color-mix(in srgb,var(--accent) 62%,var(--line));border-bottom:1.5px solid color-mix(in srgb,var(--accent) 62%,var(--line));transform:rotate(45deg)}
.aa-sp-overhead.is-peer{font-size:0.7rem;padding:4px 9px;color:var(--fg);border-color:color-mix(in srgb,var(--accent) 44%,var(--line))}
.aa-sp-overhead.is-peer::after{border-right-color:color-mix(in srgb,var(--accent) 44%,var(--line));border-bottom-color:color-mix(in srgb,var(--accent) 44%,var(--line))}
.aa-sp-overhead.is-up{border-color:color-mix(in srgb,var(--up) 68%,var(--line))}
.aa-sp-overhead.is-up::after{border-right-color:color-mix(in srgb,var(--up) 68%,var(--line));border-bottom-color:color-mix(in srgb,var(--up) 68%,var(--line))}
.aa-sp-overhead.is-down{border-color:color-mix(in srgb,var(--down) 68%,var(--line))}
.aa-sp-overhead.is-down::after{border-right-color:color-mix(in srgb,var(--down) 68%,var(--line));border-bottom-color:color-mix(in srgb,var(--down) 68%,var(--line))}
.aa-sp-overhead.is-warn{border-color:color-mix(in srgb,var(--warn) 68%,var(--line))}
.aa-sp-overhead.is-warn::after{border-right-color:color-mix(in srgb,var(--warn) 68%,var(--line));border-bottom-color:color-mix(in srgb,var(--warn) 68%,var(--line))}
.aa-sp-overhead.is-prev{opacity:0.9;font-size:0.67rem;line-height:1.34;padding:3.5px 9px;background:color-mix(in srgb,var(--card2) 94%,var(--bg));border:1px solid color-mix(in srgb,var(--line) 86%,var(--fg));color:var(--fg);box-shadow:var(--card-hairline);animation:aaSpPrevIn var(--fx-base) var(--ease-out)}
.aa-sp-overhead.is-prev::after{display:none}
@keyframes aaSpPrevIn{from{opacity:.45;transform:translateY(3px)}to{opacity:.9;transform:none}}
.aa-sp-fighter{border:0;background:transparent;border-radius:var(--radius-sm);padding:2px 4px 1px;display:inline-flex;flex-direction:column;align-items:center;gap:2px;cursor:inherit;font-family:inherit;color:var(--fg);transition:transform var(--fx-fast) var(--ease-press),opacity var(--fx-fast) var(--ease-standard)}
.aa-sp-fighter:hover{transform:translateY(-2px)}
.aa-sp-fighter.is-on .aa-chibi-img{filter:drop-shadow(0 4px 10px color-mix(in srgb,var(--accent) 44%,transparent))}
.aa-sp-fighter .aa-chibi-stack{width:60px;height:60px;display:inline-flex;align-items:flex-end;justify-content:center;animation:aaSpPetFloat 2600ms ease-in-out infinite}
.aa-sp-fighter.is-on .aa-chibi-stack{width:68px;height:68px}
.aa-sp-fighter.is-running .aa-chibi-stack{animation:aaSpPetRun 1100ms ease-in-out infinite}
.aa-sp-fighter .aa-chibi-img{max-width:100%;max-height:100%;width:auto;height:100%;object-fit:contain;filter:drop-shadow(0 4px 7px color-mix(in srgb,var(--bg) 68%,transparent));pointer-events:none}
.aa-sp-fighter .aa-chibi-img.is-blink-ov{display:none}
.aa-sp-f-meta{display:inline-flex;align-items:center;gap:4px;padding:1.5px 7px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 92%,var(--bg));border:1px solid var(--line-soft);box-shadow:var(--card-hairline);white-space:nowrap}
.aa-sp-fighter.is-on .aa-sp-f-meta{border-color:color-mix(in srgb,var(--accent) 52%,var(--line))}
.aa-sp-f-name{font-size:0.65rem;font-weight:700;color:var(--fg-strong);max-width:78px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-sp-f-ret{font-family:var(--font-mono);font-size:0.63rem;font-weight:600;font-variant-numeric:tabular-nums}
.aa-sp-f-clk{font-family:var(--font-mono);font-size:0.6rem;color:var(--dim);padding-left:3px;border-left:1px solid var(--line-soft);font-variant-numeric:tabular-nums}
.aa-sp-hold-slot{position:relative;display:inline-flex;flex-direction:column;align-items:center;pointer-events:auto;cursor:default}
.aa-sp-hold-pill{display:inline-flex;align-items:center;gap:4px;padding:1px 7px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card2) 92%,var(--bg));border:1px solid var(--line);box-shadow:var(--card-hairline);color:var(--fg);font-family:inherit;font-size:0.62rem;line-height:1.4;cursor:pointer;white-space:nowrap;max-width:176px;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-hold-pill:hover,.aa-sp-hold-pill.is-open{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 42%,var(--card2))}
.aa-sp-hold-pill:active{transform:scale(.97)}
.aa-sp-hold-nm{max-width:68px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600;color:var(--fg-strong)}
.aa-sp-hold-pnl{font-family:var(--font-mono);font-weight:700;font-variant-numeric:tabular-nums}
.aa-sp-hold-cnt{color:var(--dim);font-size:0.59rem}
.aa-sp-hold-pop{position:absolute;top:calc(100% + 4px);left:50%;transform:translateX(-50%);z-index:199;min-width:168px;max-width:216px;padding:4px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 98%,var(--bg));border:1px solid color-mix(in srgb,var(--accent) 46%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);display:flex;flex-direction:column;gap:2px}
.aa-sp-hold-pop.is-upward{top:auto;bottom:calc(100% + 4px)}
.aa-sp-hold-row{display:flex;align-items:center;gap:6px;width:100%;padding:3px 6px;border:1px solid transparent;border-radius:var(--radius-sm);background:var(--card2);color:var(--fg);font:inherit;font-size:0.65rem;cursor:pointer;text-align:left;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard)}
.aa-sp-hold-row:hover{border-color:var(--accent);background:color-mix(in srgb,var(--accent-bg) 44%,var(--card2))}
.aa-sp-hold-rn{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;font-weight:600;color:var(--fg-strong)}
.aa-sp-hold-rw{flex:0 0 auto;font-family:var(--font-mono);font-size:0.61rem;color:var(--dim);font-variant-numeric:tabular-nums}
.aa-sp-hold-rp{flex:0 0 auto;font-family:var(--font-mono);font-size:0.63rem;font-weight:700;font-variant-numeric:tabular-nums}
.aa-sp-menu{position:relative;display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,transparent);border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-dot-wrap{position:relative;width:9px;height:9px;flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center;margin:0 2px}
.aa-sp-dot{width:8px;height:8px;border-radius:50%;background:var(--down-solid)}
.aa-sp-dot-ring{position:absolute;inset:0;border-radius:50%;border:1.5px solid var(--down-solid);animation:aaSpPulse 1800ms ease-out infinite}
.aa-sp-hud-mid.is-paused .aa-sp-dot{background:var(--warn)}
.aa-sp-hud-mid.is-paused .aa-sp-dot-ring{border-color:var(--warn);animation:none}
.aa-sp-evo{display:inline-flex;align-items:center;font-family:var(--font-mono);font-size:0.63rem;font-weight:700;color:var(--up-ink);font-variant-numeric:tabular-nums;white-space:nowrap}
.aa-sp-evo:empty{display:none}
.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk{display:inline-flex;align-items:center;justify-content:center;gap:3px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-family:inherit;font-size:0.68rem;font-weight:600;cursor:pointer;padding:2px 7px;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-ibtn:hover:not(:disabled),.aa-sp-chip:hover:not(:disabled),.aa-sp-stk:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 52%,var(--card2))}
.aa-sp-ibtn:active:not(:disabled),.aa-sp-chip:active:not(:disabled),.aa-sp-stk:active:not(:disabled),.aa-sp-bub-x:active,.aa-sp-bub-more:active,.aa-sp-hold-row:active{transform:scale(.96)}
.aa-sp-ibtn:focus-visible,.aa-sp-chip:focus-visible,.aa-sp-stk:focus-visible,.aa-sp-bub-x:focus-visible,.aa-sp-bub-more:focus-visible,.aa-sp-hold-pill:focus-visible,.aa-sp-hold-row:focus-visible,.aa-sp-fighter:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-sp-ibtn:disabled,.aa-sp-chip:disabled{opacity:.45;cursor:not-allowed}
.aa-sp-chip.is-on,.aa-sp-ibtn.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink)}
.aa-sp-ibtn.is-warn{background:var(--warn-bg);border-color:var(--warn);color:var(--warn-ink)}
.aa-sp-ibtn.is-up{background:var(--up-bg);border-color:var(--up);color:var(--up-ink)}
.aa-sp-ibtn.is-danger{background:var(--danger-bg);border-color:var(--danger);color:var(--danger-ink)}
.aa-sp-stk{border-radius:var(--radius-pill);background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 42%,transparent);color:var(--accent-ink);padding:1px 8px}
.aa-sp-acct{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-size:0.71rem;color:var(--dim)}
.aa-sp-pos-row,.aa-sp-bar{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.aa-sp-feed{max-height:190px;overflow-y:auto;display:flex;flex-direction:column;gap:5px;padding:8px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border:1px solid color-mix(in srgb,var(--accent) 36%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-feed-row{display:flex;align-items:baseline;gap:5px;font-size:0.69rem;color:var(--dim);line-height:1.38}
.aa-sp-feed-row b{color:var(--fg);font-weight:600}
html[data-userfx="off"] :is(.aa-sp-bub,.aa-sp-bub.is-enter,.aa-sp-overhead,.aa-sp-fighter .aa-chibi-stack,.aa-sp-dot-ring,.aa-sp-bub-x,.aa-sp-bub-more,.aa-sp-hold-pill,.aa-sp-hold-row,.aa-sp-fighters-layer,.aa-sp-fighter,.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk,.aa-sp-track-fill,.aa-sp-track-dot){animation:none;transition:none}
@media (prefers-reduced-motion:reduce){:is(.aa-sp-bub,.aa-sp-bub.is-enter,.aa-sp-overhead,.aa-sp-fighter .aa-chibi-stack,.aa-sp-dot-ring,.aa-sp-bub-x,.aa-sp-bub-more,.aa-sp-hold-pill,.aa-sp-hold-row,.aa-sp-fighters-layer,.aa-sp-fighter,.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk,.aa-sp-track-fill,.aa-sp-track-dot){animation:none;transition:none}}
`;

export function ensureSpectateCss(doc) {
  const d = doc || (typeof document !== 'undefined' ? document : null);
  if (!d?.head || d.getElementById?.(SPECTATE_STYLE_ID)) return;
  const st = d.createElement?.('style');
  if (st) { st.id = SPECTATE_STYLE_ID; st.textContent = SPECTATE_CSS; d.head.appendChild(st); }
}

export function isOrderMutationRequest(input, init, baseOrigin) {
  const rawUrl = typeof input === 'string' ? input : (input instanceof URL ? input.href : (typeof input?.url === 'string' ? input.url : ''));
  const method = String(init?.method || (typeof input === 'object' && input?.method) || 'GET').toUpperCase();
  if (method === 'GET' || method === 'HEAD' || !rawUrl) return false;
  const origin = (baseOrigin && baseOrigin !== 'null') ? baseOrigin : 'http://localhost';
  try {
    const u = new URL(rawUrl, origin);
    if (u.origin !== origin) return false;
    const p = u.pathname || '';
    return /^\/api\/(?:order|condition)\//.test(p)
      || /^\/api\/p\/sim\/universe\/[^/]+\/(?:order|cond_order|pass|reset|delete)(?:\/|$)/.test(p);
  } catch {
    return false;
  }
}

export function buildSpectateBubbleHtml(b) {
  const toneCls = b.tone === 'up' ? ' is-up' : (b.tone === 'down' ? ' is-down' : (b.tone === 'warn' ? ' is-warn' : ''));
  const stkBtn = b.ts_code
    ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(b.ts_code)}" data-sp-kname="${esc(b.stock_name || b.ts_code)}">${esc(b.stock_name || b.ts_code)}</button>`
    : '';
  const blindTag = b.blind_translated ? '<span class="aa-badge is-sleeping">🕶️ 盲测还原</span>' : '';
  const mainTxt = b.thought ? `“${esc(b.thought)}”` : esc(b.detail || '');
  const subTxt = (b.thought && b.detail && b.detail !== b.thought) ? esc(b.detail) : '';
  const pillTxt = b.price_pill ? `<span class="aa-mono">${esc(b.price_pill)}</span>` : '';
  const hasOwner = Boolean(b.agent_name || b.chibi_skin || b.agent_id);
  const ownerHtml = hasOwner
    ? `<span class="aa-sp-bub-pet" title="${esc(b.agent_name || b.agent_id || '')}">${renderPetAvatarImg(resolveChibiSkinId(b.chibi_skin || '', { agent_id: b.agent_id || '', name: b.agent_name || '' }), { size: 18 })}${b.agent_name ? `<span class="aa-sp-bub-pname">${esc(b.agent_name)}</span>` : ''}</span>`
    : '';
  const bKey = bubbleKey(b);
  return `
    <div class="aa-sp-bub${toneCls}" data-sp-bub-seq="${esc(bKey)}">
      <div class="aa-sp-bub-hd">
        ${ownerHtml}
        <span>${esc(b.icon || '🤖')}</span>
        <span class="aa-sp-bub-kind">${esc(b.kind || 'AI 动态')}</span>
        ${stkBtn}${blindTag}
        <span class="aa-sp-bub-tm">${esc(b.sim_time || '')}</span>
        <button type="button" class="aa-sp-bub-x" data-sp-dismiss="${esc(bKey)}" aria-label="关闭气泡">✕</button>
      </div>
      ${mainTxt ? `<div class="aa-sp-bub-thought">${mainTxt}</div>` : ''}
      ${(subTxt || pillTxt) ? `<div class="aa-sp-bub-det">${subTxt}${subTxt && pillTxt ? ' · ' : ''}${pillTxt}</div>` : ''}
    </div>
  `;
}

export function buildSpectateHudMidHtml(m) {
  const sess = m.simSession || {};
  const ctrl = m.control || { paused: false, pace: 'normal' };
  const paused = Boolean(ctrl.paused);
  const dayIdx = sess.day_index || 1;
  const campDays = sess.campaign_days || 5;
  const hmStr = sess.as_of_date ? String(sess.as_of_time || '08:30').slice(0, 5) : '--:--';
  const progPct = sess.as_of_date ? computeTradingProgressPct(sess.as_of_time, Boolean(sess.reveal || sess.revealed)) : 0;
  const evoTargetHm = (m.animating && m.targetTimeHm && m.targetTimeHm !== hmStr) ? m.targetTimeHm : '';
  const timeSlotTip = evoTargetHm ? ' title="K线/分时正按分钟丝滑流逝演进，AI 同时在后台思考下一步"' : '';
  const paceId = PACE_META[ctrl.pace] ? ctrl.pace : 'normal';
  const [paceLbl, paceTip] = PACE_META[paceId];
  const retVal = sess.return_pct ?? sess.pnl_pct;
  const retCls = clsSign(retVal, 'aa-up', 'aa-down');
  const multiPet = Array.isArray(m.peerReplays) && m.peerReplays.length >= 2;
  const scopeAll = m.bubbleScope !== 'current';
  const scopeBtn = multiPet
    ? `<button type="button" class="aa-sp-chip${scopeAll ? ' is-on' : ''}" data-sp-act="cycle-bubble-scope" data-sp-bubble-scope="${scopeAll ? 'all' : 'current'}" title="${scopeAll ? '正在聚合全场参战宠物的动态气泡（点击切为仅播报当前席位）' : '仅播报当前观战席位的气泡（点击切为聚合全场参战宠物的全场播报）'}">📡 ${scopeAll ? '全场播报' : '仅当前'}</button>`
    : '';

  return `
    <span class="aa-sp-hud-playgrp">
      <span class="aa-sp-dot-wrap" aria-hidden="true"><span class="aa-sp-dot-ring"></span><span class="aa-sp-dot"></span></span>
      <button type="button" class="aa-sp-ibtn ${paused ? 'is-up' : 'is-warn'}" data-sp-act="toggle-pause" title="快捷键 Space 暂停或继续全场比赛时钟"${m.campaignFinished ? ' disabled' : ''}>${paused ? '▶ 继续' : '⏸ 暂停'}</button>
      <button type="button" class="aa-sp-chip is-on" data-sp-act="cycle-pace" data-sp-pace-cur="${paceId}" title="${paceTip}"${m.campaignFinished ? ' disabled' : ''}>${paceLbl}</button>
    </span>
    <div class="aa-sp-prog" title="第 ${dayIdx}/${campDays} 交易日 · 当日盘中推演进度 ${progPct}%">
      <span class="aa-sp-day">第${dayIdx}/${campDays}日</span>
      <span class="aa-sp-hm-edge">09:30</span>
      <div class="aa-sp-track" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progPct}">
        <span class="aa-sp-track-fill" style="width:${progPct}%"></span>
        <span class="aa-sp-track-mid" title="11:30 / 13:00 午间休市分界"></span>
        <span class="aa-sp-track-dot" style="left:${progPct}%"></span>
      </div>
      <span class="aa-sp-hm-edge">15:00</span>
      <span class="aa-sp-hm-slot${evoTargetHm ? ' is-evo' : ''}"${timeSlotTip}><span class="aa-sp-hm-cur">${esc(hmStr)}</span><span class="aa-sp-evo">${evoTargetHm ? `→${esc(evoTargetHm)}` : ''}</span></span>
    </div>
    ${m.campaignFinished ? `<button type="button" class="aa-sp-ibtn is-up" data-sp-act="finish-to-report" title="战役已完赛，前往查看完整战报">🏁 完赛 <span class="${retCls}">${retVal != null ? pct(retVal) : ''}</span> · 📊 战报</button>` : ''}
    <button type="button" class="aa-sp-chip${m.feedOpen ? ' is-on' : ''}" data-sp-act="toggle-feed" title="展开/收起 AI 盘中决策轨迹流">轨迹(${(m.feedItems || []).length})</button>
    ${scopeBtn}
    <button type="button" class="aa-sp-ibtn${m.menuOpen ? ' is-on' : ''}" data-sp-act="toggle-menu" title="快捷切页（盘中/板块/快讯）、持仓透视与终止战役" aria-expanded="${m.menuOpen ? 'true' : 'false'}">⋯</button>
  `;
}

export function buildSpectatePopoverHtml(m) {
  const sess = m.simSession || {};
  const retVal = sess.return_pct ?? sess.pnl_pct;
  const dayVal = sess.day_pnl_pct;
  const retCls = clsSign(retVal, 'aa-up', 'aa-down');
  const dayCls = clsSign(dayVal, 'aa-up', 'aa-down');
  const positions = Array.isArray(sess.positions) ? sess.positions : [];

  const posChips = positions.length
    ? positions.slice(0, 6).map((p) => {
        const pCls = clsSign(p.pnl_pct, 'aa-up', 'aa-down');
        return `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(p.ts_code)}" data-sp-kname="${esc(p.name)}" title="点击查看回放 K 线（自动绘出 AI 买卖点与止损线）">${esc(p.name || p.ts_code)} <span class="aa-num ${pCls}">${pct(p.pnl_pct)}</span>${p.stop_loss_1r ? `<small class="aa-mono">止${fmtNum(p.stop_loss_1r, 2)}</small>` : ''}</button>`;
      }).join('')
    : '<span class="aa-sub">当前空仓盯盘中</span>';

  const recentOps = (m.feedItems || []).slice().reverse().slice(0, 5).map((f) => `<div class="aa-sp-feed-row"><span class="aa-mono">${esc(f.sim_time || '--:--')}</span><span>${esc(f.icon)}</span><b>${esc(f.kind)}</b>${f.ts_code ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(f.ts_code)}" data-sp-kname="${esc(f.stock_name)}">${esc(f.stock_name || f.ts_code)}</button>` : ''}<span>${esc((f.thought || f.detail || '').slice(0, 32))}</span></div>`).join('');

  const feedRows = (m.feedItems || []).slice().reverse().slice(0, 10).map((f) => `
    <div class="aa-sp-feed-row">
      <span class="aa-mono">${esc(f.sim_time || '--:--')}</span>
      <span>${esc(f.icon)}</span>
      <b>${esc(f.kind)}</b>
      ${f.ts_code ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(f.ts_code)}" data-sp-kname="${esc(f.stock_name)}">${esc(f.stock_name || f.ts_code)}</button>` : ''}
      <span>${esc((f.thought || f.detail || '').slice(0, 42))}</span>
    </div>
  `).join('');

  return `
    <div class="aa-sp-menu"${m.menuOpen ? '' : ' hidden'}>
      <div class="aa-sp-acct" style="width:100%">
        <span>权益 <b class="aa-num" style="color:var(--fg-strong)">${sess.equity != null ? fmtNum(sess.equity, 0) : '—'}</b> (<b class="aa-num ${retCls}">${retVal != null ? pct(retVal) : '—'}</b>) · 当日 <b class="aa-num ${dayCls}">${dayVal != null ? pct(dayVal) : '—'}</b></span>
        ${m.blindMode ? '<span class="aa-badge is-sleeping">🕶️ 盲测传译</span>' : ''}
      </div>
      <div class="aa-sp-pos-row" style="width:100%">${posChips}</div>
      ${recentOps ? `<div style="width:100%;display:flex;flex-direction:column;gap:3px;border-top:1px dashed var(--line-soft);padding-top:5px"><span class="aa-sub" style="font-size:0.64rem">最近操作</span>${recentOps}</div>` : ''}
      <div class="aa-sp-bar" style="width:100%;justify-content:space-between">
        <div class="aa-sp-pos-row">
          <button type="button" class="aa-sp-chip" data-sp-jump="intraday.main">盘中</button>
          <button type="button" class="aa-sp-chip" data-sp-jump="sector.board">板块</button>
          <button type="button" class="aa-sp-chip" data-sp-jump="event.main">快讯</button>
          <button type="button" class="aa-sp-chip" data-sp-jump="sim.main" title="前往模拟道场查看完整账本">道场</button>
        </div>
        <div class="aa-sp-pos-row">
          <button type="button" class="aa-sp-ibtn" data-sp-act="dock-pets-bottom" title="将全场参战桌宠一键重排回底部安全区（按住 Alt 键也可临时半透明穿透看图）">🐾 桌宠贴底归位</button>
          <button type="button" class="aa-sp-ibtn" data-sp-act="exit-spectate" title="退出全屏观战回实盘（AI 在后台继续跑完战役）">🚪 退出观战</button>
          <button type="button" class="aa-sp-ibtn is-danger" data-sp-act="stop-campaign" title="立即终止并归档本场 AI 战役">⏹ 结束战役</button>
        </div>
      </div>
    </div>
    <div class="aa-sp-feed"${m.feedOpen ? '' : ' hidden'}>${feedRows || '<div class="aa-sub">暂无轨迹</div>'}</div>
  `;
}

export function buildSpectateDockHtml(m) {
  return `${buildSpectateHudMidHtml(m)}${buildSpectatePopoverHtml(m)}${renderSpectateFightersHtml(m)}`;
}

export function buildSpectateLedgerAccounts(m) {
  const peers = Array.isArray(m?.peerReplays) && m.peerReplays.length
    ? m.peerReplays
    : (m?.agentId ? [{
        agent_id: m.agentId,
        name: m.agentName || m.agentId,
        replay_uid: m.replayUid || '',
        chibi_skin: m.chibiSkin || '',
        avatar: m.avatar || null,
        theme_color: m.themeColor || '',
        positions: m.simSession?.positions || [],
        cond_orders: m.simSession?.cond_orders || [],
        pending_orders: m.simSession?.pending_orders || [],
      }] : []);
  const usedSkins = new Set();
  return peers.map((p, idx) => {
    const isCur = p.agent_id === m.agentId && (!p.replay_uid || !m.replayUid || p.replay_uid === m.replayUid);
    let skinId = resolveChibiSkinId('', p);
    if (peers.length >= 2 && usedSkins.has(skinId)) skinId = resolveChibiSkinId('', p, idx);
    usedSkins.add(skinId);
    const sess = isCur && m.simSession ? m.simSession : p;
    return {
      id: String(p.agent_id || `pet_${idx}`),
      name: String(p.name || p.agent_id || 'AI'),
      isHuman: false,
      avatarHtml: renderPetAvatarImg(skinId, { size: 18, avatar: p.avatar, themeColor: p.theme_color }),
      positions: Array.isArray(sess?.positions) ? sess.positions : (Array.isArray(p.positions) ? p.positions : []),
      cond_orders: Array.isArray(sess?.cond_orders) ? sess.cond_orders : (Array.isArray(p.cond_orders) ? p.cond_orders : []),
      pending_orders: Array.isArray(sess?.pending_orders) ? sess.pending_orders : (Array.isArray(p.pending_orders) ? p.pending_orders : []),
    };
  });
}

export { renderPixelAvatarSvg, renderSpectateFightersHtml };
