// app/plugins/agent_arena/frontend/spectate_overlay_view.js · 全站 AI 伴飞实况导播台 × 副本参战宠物同框舞台（复用 8 大模型 Q 版精灵资源）
import { esc, fmtNum, pct, clsSign } from '../../../web/shared/format.js';
import { renderPixelAvatarSvg } from './pixel_avatar.js?v=0.9.0';
import { CHIBI_SKINS, renderChibiSpriteStack, renderPetAvatarImg, resolveChibiSkinId } from './companion_sprites.js?v=0.9.0';

export const SPECTATE_LAYER_ID = 'aa-spectate-layer';
export const SPECTATE_STYLE_ID = 'aa-spectate-overlay-css';
export const SPECTATE_SS_KEY = 'v2.aa.spectateSession';
export const MAX_BUBBLES = 3;

const PACE_ORDER = ['slow', 'normal', 'fast'];
const PACE_META = {
  slow: ['🐢 慢速', '单步限幅 15m，每步留足 3.2s 观战时间（点击切换倍速）'],
  normal: ['▶ 标准', '单步限幅 20m，每步 1.8s 顺畅推进（点击切换倍速）'],
  fast: ['⚡ 全速', '解除跨度限制，快速走完战役（点击切换倍速）'],
};
export function nextSpectatePace(cur) {
  const i = PACE_ORDER.indexOf(String(cur || 'normal'));
  return PACE_ORDER[(i + 1) % PACE_ORDER.length];
}

export const SPECTATE_CSS = `
html[data-aa-spectate="1"] .sim-hud .sim-hud-steps,html[data-aa-spectate="1"] .sim-hud .sim-hud-flow{display:none}
html[data-aa-spectate="1"] .sim-hud .sim-hud-badge{background:var(--accent-solid);color:var(--accent-on)}
.aa-sp-layer{position:fixed;right:16px;bottom:14px;z-index:198;width:min(396px,calc(100vw - 76px));display:flex;flex-direction:column;align-items:stretch;gap:8px;pointer-events:none;font-family:var(--font-ui);color:var(--fg)}
.aa-sp-layer[hidden],.aa-sp-feed[hidden],.aa-sp-lf-box[hidden]{display:none}
.aa-sp-bubbles{display:flex;flex-direction:column;gap:6px;pointer-events:none}
@keyframes aaSpPopIn{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
@keyframes aaSpPulse{0%{transform:scale(.95);opacity:.9}70%{transform:scale(1.9);opacity:0}100%{transform:scale(2.1);opacity:0}}
@keyframes aaSpPetFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-2px)}}
@keyframes aaSpPetRun{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
.aa-sp-bub{pointer-events:auto;padding:9px 11px;border-radius:var(--radius-md);background:var(--card);border:1px solid color-mix(in srgb,var(--accent) 55%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--accent-solid);display:flex;flex-direction:column;gap:4px;font-size:0.74rem;animation:aaSpPopIn var(--fx-base) var(--ease-out)}
.aa-sp-bub.is-up{border-color:color-mix(in srgb,var(--up) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--up-solid)}
.aa-sp-bub.is-down{border-color:color-mix(in srgb,var(--down) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--down-solid)}
.aa-sp-bub.is-warn{border-color:color-mix(in srgb,var(--warn) 65%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline),inset 3px 0 0 var(--warn)}
.aa-sp-bub-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.aa-sp-bub-kind{font-weight:700;color:var(--fg-strong)}
.aa-sp-bub.is-up .aa-sp-bub-kind{color:var(--up-ink)}
.aa-sp-bub.is-down .aa-sp-bub-kind{color:var(--down-ink)}
.aa-sp-bub.is-warn .aa-sp-bub-kind{color:var(--warn-ink)}
.aa-sp-bub-tm{margin-left:auto;font-family:var(--font-mono);font-size:0.66rem;color:var(--dim)}
.aa-sp-bub-x{border:0;background:transparent;color:var(--dim);cursor:pointer;padding:0 4px;font-size:0.74rem;line-height:1;border-radius:var(--radius-sm);transition:color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-bub-x:hover{color:var(--fg-strong)}
.aa-sp-bub-thought{color:var(--fg-strong);line-height:1.45;font-weight:500}
.aa-sp-bub-det{color:var(--dim);font-size:0.7rem;line-height:1.4}
.aa-sp-dock{pointer-events:auto;position:relative;border-radius:var(--radius-md);background:transparent;border:0;box-shadow:none;padding:4px 2px 2px;display:flex;flex-direction:column;gap:6px;font-size:0.74rem}
.aa-sp-dock.is-paused .aa-sp-ctrl-bar{border-color:color-mix(in srgb,var(--warn) 72%,var(--line))}
.aa-sp-dock.is-mini{padding:7px 11px;gap:6px;background:color-mix(in srgb,var(--card) 92%,transparent);border:1px solid color-mix(in srgb,var(--accent) 45%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-party{display:flex;flex-direction:column;gap:4px;padding:0;background:transparent;border:0}
.aa-sp-party-row{display:flex;align-items:flex-end;justify-content:safe center;gap:10px;flex-wrap:nowrap;overflow-x:auto;padding:8px 4px 0}
.aa-sp-fighter-wrap{position:relative;display:inline-flex;flex-direction:column;align-items:center;gap:4px;flex:0 0 auto;max-width:168px}
.aa-sp-overhead{position:relative;max-width:162px;padding:4px 8px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 94%,transparent);border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));box-shadow:var(--shadow-pop);color:var(--fg-strong);font-size:0.68rem;line-height:1.35;text-align:center;word-break:break-word}
.aa-sp-overhead::after{content:'';position:absolute;left:50%;bottom:-5px;width:8px;height:8px;margin-left:-4px;background:color-mix(in srgb,var(--card) 94%,transparent);border-right:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));border-bottom:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));transform:rotate(45deg)}
.aa-sp-overhead.is-peer{font-size:0.63rem;padding:2px 6px;color:var(--dim);border-color:var(--line-soft)}
.aa-sp-overhead.is-peer::after{border-right-color:var(--line-soft);border-bottom-color:var(--line-soft)}
.aa-sp-fighter{border:0;background:transparent;border-radius:var(--radius-sm);padding:2px 4px;display:inline-flex;flex-direction:column;align-items:center;gap:2px;cursor:pointer;font-family:inherit;color:var(--fg);transition:transform var(--fx-fast) var(--ease-press),opacity var(--fx-fast) var(--ease-standard)}
.aa-sp-fighter:hover{transform:translateY(-2px)}
.aa-sp-fighter:active{transform:scale(.96)}
.aa-sp-fighter.is-on .aa-chibi-img{filter:drop-shadow(0 4px 10px color-mix(in srgb,var(--accent) 42%,transparent))}
.aa-sp-fighter .aa-chibi-stack{width:58px;height:58px;display:inline-flex;align-items:flex-end;justify-content:center;animation:aaSpPetFloat 2600ms ease-in-out infinite}
.aa-sp-fighter.is-on .aa-chibi-stack{width:70px;height:70px}
.aa-sp-fighter.is-running .aa-chibi-stack{animation:aaSpPetRun 1100ms ease-in-out infinite}
.aa-sp-fighter .aa-chibi-img{max-width:100%;max-height:100%;width:auto;height:100%;object-fit:contain;filter:drop-shadow(0 4px 7px color-mix(in srgb,var(--bg) 68%,transparent))}
.aa-sp-fighter .aa-chibi-img.is-blink-ov{display:none}
.aa-sp-f-meta{display:inline-flex;align-items:center;gap:4px;padding:1px 6px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 82%,transparent);box-shadow:var(--card-hairline);white-space:nowrap}
.aa-sp-f-name{font-size:0.65rem;font-weight:700;color:var(--fg-strong);max-width:74px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.aa-sp-f-ret{font-family:var(--font-mono);font-size:0.63rem;font-weight:600}
.aa-sp-ctrl-bar{display:flex;align-items:center;gap:5px;flex-wrap:nowrap;padding:6px 8px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--card) 92%,transparent);border:1px solid color-mix(in srgb,var(--accent) 40%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-ctrl-bar .aa-sp-clock{margin-left:auto;font-size:0.66rem;padding:1px 6px}
.aa-sp-menu{position:relative;display:flex;align-items:center;gap:5px;flex-wrap:wrap;padding:7px 9px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,transparent);border:1px solid color-mix(in srgb,var(--accent) 42%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-menu[hidden]{display:none}
.aa-sp-hd{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.aa-sp-dot-wrap{position:relative;width:9px;height:9px;flex:0 0 auto;display:inline-flex;align-items:center;justify-content:center}
.aa-sp-dot{width:8px;height:8px;border-radius:50%;background:var(--down-solid)}
.aa-sp-dot-ring{position:absolute;inset:0;border-radius:50%;border:1.5px solid var(--down-solid);animation:aaSpPulse 1800ms ease-out infinite}
.aa-sp-dock.is-paused .aa-sp-dot{background:var(--warn)}
.aa-sp-dock.is-paused .aa-sp-dot-ring{border-color:var(--warn);animation:none}
.aa-sp-name{font-weight:700;color:var(--fg-strong);font-size:0.8rem;display:inline-flex;align-items:center;gap:5px}
.aa-sp-evo{display:inline-flex;align-items:center;gap:3px;padding:1px 6px;border-radius:var(--radius-pill);font-family:var(--font-mono);font-size:0.65rem;font-weight:600;color:var(--up-ink);background:var(--up-bg);border:1px solid color-mix(in srgb,var(--up) 42%,transparent)}
.aa-sp-clock{margin-left:auto;font-family:var(--font-mono);font-size:0.7rem;color:var(--accent-ink);background:var(--accent-bg);padding:1px 7px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent) 38%,transparent)}
.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk{display:inline-flex;align-items:center;justify-content:center;gap:3px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);font-family:inherit;font-size:0.69rem;font-weight:600;cursor:pointer;padding:2px 7px;white-space:nowrap;transition:background var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-sp-ibtn:hover:not(:disabled),.aa-sp-chip:hover:not(:disabled),.aa-sp-stk:hover:not(:disabled){border-color:var(--accent);color:var(--fg-strong);background:color-mix(in srgb,var(--accent-bg) 52%,var(--card2))}
.aa-sp-ibtn:active:not(:disabled),.aa-sp-chip:active:not(:disabled),.aa-sp-stk:active:not(:disabled),.aa-sp-bub-x:active{transform:scale(.96)}
.aa-sp-ibtn:focus-visible,.aa-sp-chip:focus-visible,.aa-sp-stk:focus-visible,.aa-sp-bub-x:focus-visible,.aa-sp-inp:focus-visible,.aa-sp-fighter:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
.aa-sp-ibtn:disabled,.aa-sp-chip:disabled{opacity:.45;cursor:not-allowed}
.aa-sp-chip.is-on{background:var(--accent-bg);border-color:var(--accent);color:var(--accent-ink)}
.aa-sp-ibtn.is-warn{background:var(--warn-bg);border-color:var(--warn);color:var(--warn-ink)}
.aa-sp-ibtn.is-up{background:var(--up-bg);border-color:var(--up);color:var(--up-ink)}
.aa-sp-ibtn.is-danger{background:var(--danger-bg);border-color:var(--danger);color:var(--danger-ink)}
.aa-sp-stk{border-radius:var(--radius-pill);background:var(--accent-bg);border-color:color-mix(in srgb,var(--accent) 42%,transparent);color:var(--accent-ink);padding:1px 8px}
.aa-sp-status{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft)}
.aa-sp-status-lbl{font-weight:700;color:var(--fg-strong)}
.aa-sp-thought{padding:6px 8px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--accent-bg) 34%,var(--card2));border-left:2.5px solid var(--accent);color:var(--fg);line-height:1.45;font-size:0.73rem}
.aa-sp-acct{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;font-size:0.71rem;color:var(--dim)}
.aa-sp-pos-row,.aa-sp-bar,.aa-sp-peers{display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.aa-sp-lf-box{display:flex;align-items:center;gap:5px;padding:6px 7px;border-radius:var(--radius-sm);background:var(--card2);border:1px dashed var(--warn)}
.aa-sp-inp{flex:1 1 120px;min-width:0;height:24px;padding:0 7px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card);color:var(--fg);font-family:inherit;font-size:0.71rem;outline:none}
.aa-sp-feed{max-height:180px;overflow-y:auto;display:flex;flex-direction:column;gap:5px;padding:8px 10px;border-radius:var(--radius-md);background:color-mix(in srgb,var(--card) 96%,transparent);backdrop-filter:var(--pop-blur);-webkit-backdrop-filter:var(--pop-blur);border:1px solid color-mix(in srgb,var(--accent) 36%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline)}
.aa-sp-feed-row{display:flex;align-items:baseline;gap:5px;font-size:0.69rem;color:var(--dim);line-height:1.38}
.aa-sp-feed-row b{color:var(--fg);font-weight:600}
html[data-userfx="off"] :is(.aa-sp-bub,.aa-sp-overhead,.aa-sp-fighter .aa-chibi-stack,.aa-sp-dot-ring,.aa-sp-bub-x,.aa-sp-fighter,.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk){animation:none;transition:none}
@media (prefers-reduced-motion:reduce){:is(.aa-sp-bub,.aa-sp-overhead,.aa-sp-fighter .aa-chibi-stack,.aa-sp-dot-ring,.aa-sp-bub-x,.aa-sp-fighter,.aa-sp-ibtn,.aa-sp-chip,.aa-sp-stk){animation:none;transition:none}}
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

function resolveDungeonFighterPose(peer, isCur, isLeader, m) {
  if (m.campaignFinished) return Number(peer.return_pct || 0) >= 0 ? 'proud' : 'sit';
  if (m.control?.paused) return 'sit';
  if (isCur) {
    if (m.animating) return 'run';
    const lbl = String(m.agentStatus?.label || '') + String(m.agentStatus?.icon || '');
    if (/买|卖|成交|出手|止盈/.test(lbl)) return 'happy';
    if (/止损|回撤|警告|异常/.test(lbl)) return 'dizzy';
    if (/扫|搜|板块|龙头|行情/.test(lbl)) return 'search';
    if (/读|复盘|研报|新闻|快讯/.test(lbl)) return 'read';
    return 'think';
  }
  if (isLeader && Number(peer.return_pct || 0) > 0) return 'proud';
  if (Number(peer.return_pct || 0) < -1.5) return 'think';
  return 'search';
}

function renderDungeonPartyStageHtml(m, retVal) {
  const rawPeers = Array.isArray(m.peerReplays) && m.peerReplays.length
    ? m.peerReplays
    : [{ agent_id: m.agentId || 'solo', name: m.agentName || 'AI', replay_uid: m.replayUid || '', theme_color: m.themeColor, return_pct: retVal }];
  let bestAid = '', bestRet = -Infinity;
  for (const p of rawPeers) {
    const rv = Number(p.return_pct);
    if (Number.isFinite(rv) && rv > bestRet) { bestRet = rv; bestAid = p.agent_id; }
  }
  const multi = rawPeers.length >= 2;
  const usedSkins = new Set();
  const st = m.agentStatus || { icon: '📡', label: '等待推演…', thought: '' };
  const fightersHtml = rawPeers.map((p, idx) => {
    const isCur = p.agent_id === m.agentId && (!p.replay_uid || !m.replayUid || p.replay_uid === m.replayUid);
    let skinId = resolveChibiSkinId('', p);
    if (multi && usedSkins.has(skinId)) skinId = resolveChibiSkinId('', p, idx);
    usedSkins.add(skinId);
    const pose = resolveDungeonFighterPose(p, isCur, p.agent_id === bestAid && multi, m);
    const size = isCur ? 70 : 58;
    const rv = isCur && retVal != null ? retVal : p.return_pct;
    const rCls = clsSign(rv, 'aa-up', 'aa-down');
    const swAttrs = multi ? ` data-sp-switch-agent="${esc(p.agent_id)}" data-sp-switch-uid="${esc(p.replay_uid)}"` : '';
    const tip = multi
      ? `点击秒切全景视角跟随「${p.name}」（${CHIBI_SKINS[skinId]?.label || skinId}）`
      : `「${p.name}」（${CHIBI_SKINS[skinId]?.label || skinId}）正在副本实况推演`;
    let bubHtml = '';
    if (isCur) {
      const txt = st.thought ? `“${esc(String(st.thought).slice(0, 44))}”` : esc(String(st.label || '推演中').slice(0, 26));
      const kBtn = st.ts_code
        ? ` <button type="button" class="aa-sp-stk" data-sp-kline="${esc(st.ts_code)}" data-sp-kname="${esc(st.stock_name || st.ts_code)}">${esc(st.stock_name || st.ts_code)}</button>`
        : '';
      bubHtml = `<div class="aa-sp-overhead">${esc(st.icon || '🔭')} ${txt}${kBtn}</div>`;
    } else if (multi) {
      const peerTag = p.agent_id === bestAid && Number(rv || 0) > 0 ? '👑 领跑' : (p.last_label || '参战中');
      bubHtml = `<div class="aa-sp-overhead is-peer">${esc(String(peerTag).slice(0, 14))}</div>`;
    }
    return `<div class="aa-sp-fighter-wrap">${bubHtml}<button type="button" class="aa-sp-fighter${isCur ? ' is-on' : ''}${pose === 'run' ? ' is-running' : ''}"${swAttrs} title="${esc(tip)}">${renderChibiSpriteStack(skinId, pose, { size })}<span class="aa-sp-f-meta"><span class="aa-sp-f-name">${p.agent_id === bestAid && multi ? '👑 ' : ''}${esc(p.name)}</span><span class="aa-sp-f-ret ${rCls}">${rv != null ? pct(rv) : '待命'}</span></span></button></div>`;
  }).join('');
  return `<div class="aa-sp-party"><div class="aa-sp-party-row">${fightersHtml}</div></div>`;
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
  return `
    <div class="aa-sp-bub${toneCls}" data-sp-bub-seq="${esc(b.seq)}">
      <div class="aa-sp-bub-hd">
        <span>${esc(b.icon || '🤖')}</span>
        <span class="aa-sp-bub-kind">${esc(b.kind || 'AI 动态')}</span>
        ${stkBtn}${blindTag}
        <span class="aa-sp-bub-tm">${esc(b.sim_time || '')}</span>
        <button type="button" class="aa-sp-bub-x" data-sp-dismiss="${esc(b.seq)}" aria-label="关闭气泡">✕</button>
      </div>
      ${mainTxt ? `<div class="aa-sp-bub-thought">${mainTxt}</div>` : ''}
      ${(subTxt || pillTxt) ? `<div class="aa-sp-bub-det">${subTxt}${subTxt && pillTxt ? ' · ' : ''}${pillTxt}</div>` : ''}
    </div>
  `;
}

export function buildSpectateDockHtml(m) {
  const sess = m.simSession || {};
  const st = m.agentStatus || { icon: '📡', label: '等待 AI 推演…', thought: '' };
  const ctrl = m.control || { paused: false, pace: 'normal' };
  const paused = Boolean(ctrl.paused);
  const clockStr = sess.as_of_date
    ? `第${sess.day_index || 1}/${sess.campaign_days || 5}日 ${(sess.as_of_time || '08:30').slice(0, 5)}`
    : '--:--';
  const evoTargetHm = (m.animating && m.targetTimeHm && m.targetTimeHm !== (sess.as_of_time || '').slice(0, 5)) ? m.targetTimeHm : '';
  const evoBadge = evoTargetHm ? `<span class="aa-sp-evo" title="K线/分时正按分钟丝滑流逝演进，AI 同时在后台思考下一步">🎬 →${esc(evoTargetHm)}</span>` : '';
  const retVal = sess.return_pct ?? sess.pnl_pct;
  const dayVal = sess.day_pnl_pct;
  const retCls = clsSign(retVal, 'aa-up', 'aa-down');
  const dayCls = clsSign(dayVal, 'aa-up', 'aa-down');
  const positions = Array.isArray(sess.positions) ? sess.positions : [];
  const mainSkin = resolveChibiSkinId('', { agent_id: m.agentId, name: m.agentName, theme_color: m.themeColor });

  if (m.minimized) {
    return `
      <div class="aa-sp-hd">
        <span class="aa-sp-dot-wrap" aria-hidden="true"><span class="aa-sp-dot-ring"></span><span class="aa-sp-dot"></span></span>
        <span class="aa-sp-name">${renderPetAvatarImg(mainSkin, { size: 18 })} ${esc(m.agentName || 'AI')}</span>
        <span class="aa-sub">${esc(st.icon)} ${esc((st.label || '').slice(0, 14))}</span>
        <span class="aa-num ${retCls}"><b>${retVal != null ? pct(retVal) : '—'}</b></span>
        ${evoBadge}<span class="aa-sp-clock">${esc(clockStr)}</span>
        <button type="button" class="aa-sp-ibtn" data-sp-act="toggle-mini" title="展开实况导播台">▢ 展开</button>
      </div>
    `;
  }

  const posChips = positions.length
    ? positions.slice(0, 4).map((p) => {
        const pCls = clsSign(p.pnl_pct, 'aa-up', 'aa-down');
        return `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(p.ts_code)}" data-sp-kname="${esc(p.name)}" title="点击查看回放 K 线（自动绘出 AI 买卖点与止损线）">${esc(p.name || p.ts_code)} <span class="aa-num ${pCls}">${pct(p.pnl_pct)}</span>${p.stop_loss_1r ? `<small class="aa-mono">止${fmtNum(p.stop_loss_1r, 2)}</small>` : ''}</button>`;
      }).join('')
    : '<span class="aa-sub">当前空仓盯盘中</span>';

  const feedRows = (m.feedItems || []).slice().reverse().slice(0, 10).map((f) => `
    <div class="aa-sp-feed-row">
      <span class="aa-mono">${esc(f.sim_time || '--:--')}</span>
      <span>${esc(f.icon)}</span>
      <b>${esc(f.kind)}</b>
      ${f.ts_code ? `<button type="button" class="aa-sp-stk" data-sp-kline="${esc(f.ts_code)}" data-sp-kname="${esc(f.stock_name)}">${esc(f.stock_name || f.ts_code)}</button>` : ''}
      <span>${esc((f.thought || f.detail || '').slice(0, 42))}</span>
    </div>
  `).join('');

  const lfRem = m.lifeline ? Number(m.lifeline.remaining ?? 1) : 1;
  const paceId = PACE_META[ctrl.pace] ? ctrl.pace : 'normal';
  const [paceLbl, paceTip] = PACE_META[paceId];

  return `
    ${renderDungeonPartyStageHtml(m, retVal)}
    ${m.campaignFinished ? `
      <div class="aa-sp-status">
        <span>🏁</span>
        <span class="aa-sp-status-lbl">战役已完赛！终局 <span class="${retCls}">${retVal != null ? pct(retVal) : '—'}</span></span>
        <button type="button" class="aa-sp-ibtn is-up" data-sp-act="finish-to-report" style="margin-left:auto">📊 战报</button>
      </div>
    ` : ''}
    <div class="aa-sp-ctrl-bar">
      <span class="aa-sp-dot-wrap" aria-hidden="true"><span class="aa-sp-dot-ring"></span><span class="aa-sp-dot"></span></span>
      <button type="button" class="aa-sp-ibtn ${paused ? 'is-up' : 'is-warn'}" data-sp-act="toggle-pause" title="快捷键 Space 暂停或继续 AI 推演"${m.campaignFinished ? ' disabled' : ''}>${paused ? '▶ 继续' : '⏸ 暂停'}</button>
      <button type="button" class="aa-sp-chip is-on" data-sp-act="cycle-pace" data-sp-pace-cur="${paceId}" title="${paceTip}"${m.campaignFinished ? ' disabled' : ''}>${paceLbl}</button>
      <button type="button" class="aa-sp-ibtn" data-sp-act="toggle-lifeline" title="向 AI 投递今日师父锦囊（剩余 ${lfRem} 张）"${lfRem <= 0 ? ' disabled' : ''}>🧧 锦囊(${lfRem})</button>
      ${evoBadge}<span class="aa-sp-clock">${esc(clockStr)}</span>
      <button type="button" class="aa-sp-ibtn" data-sp-act="toggle-menu" title="更多观战操作（盘中/板块/快讯/轨迹/退出/结束）" aria-expanded="${m.menuOpen ? 'true' : 'false'}">⋯</button>
      <button type="button" class="aa-sp-ibtn" data-sp-act="toggle-mini" title="收起为迷你条">—</button>
    </div>
    <div class="aa-sp-menu"${m.menuOpen ? '' : ' hidden'}>
      <div class="aa-sp-acct" style="width:100%">
        <span>权益 <b class="aa-num" style="color:var(--fg-strong)">${sess.equity != null ? fmtNum(sess.equity, 0) : '—'}</b> (<b class="aa-num ${retCls}">${retVal != null ? pct(retVal) : '—'}</b>) · 当日 <b class="aa-num ${dayCls}">${dayVal != null ? pct(dayVal) : '—'}</b></span>
        ${m.blindMode ? '<span class="aa-badge is-sleeping">🕶️ 盲测传译</span>' : ''}
      </div>
      <div class="aa-sp-pos-row" style="width:100%">${posChips}</div>
      <div class="aa-sp-bar" style="width:100%;justify-content:space-between">
        <div class="aa-sp-pos-row">
          <button type="button" class="aa-sp-chip" data-sp-jump="intraday.main">盘中</button>
          <button type="button" class="aa-sp-chip" data-sp-jump="sector.board">板块</button>
          <button type="button" class="aa-sp-chip" data-sp-jump="event.main">快讯</button>
          <button type="button" class="aa-sp-chip" data-sp-act="toggle-feed">轨迹(${(m.feedItems || []).length})</button>
        </div>
        <div class="aa-sp-pos-row">
          <button type="button" class="aa-sp-ibtn" data-sp-act="exit-spectate" title="退出全屏观战回实盘（AI 在后台继续跑完战役）">🚪 退出观战</button>
          <button type="button" class="aa-sp-ibtn is-danger" data-sp-act="stop-campaign" title="立即终止并归档本场 AI 战役">⏹ 结束</button>
        </div>
      </div>
    </div>
    <div class="aa-sp-lf-box"${m.lifelineOpen ? '' : ' hidden'}>
      <input type="text" class="aa-sp-inp" data-sp-lf-input placeholder="给 AI 塞一句盘中提醒或线索…" value="${esc(m.lifelineDraft || '')}" />
      <button type="button" class="aa-sp-ibtn is-warn" data-sp-act="send-lifeline">发送</button>
    </div>
    <div class="aa-sp-feed"${m.feedOpen ? '' : ' hidden'}>${feedRows || '<div class="aa-sub">暂无轨迹</div>'}</div>
  `;
}

export { renderPixelAvatarSvg };
