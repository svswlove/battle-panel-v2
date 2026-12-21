// app/plugins/agent_arena/frontend/companion_social.js · 多宠近距离感应与事件联动日常互动引擎
// 职责：监测多只桌面伴侣的实时距离与空闲状态，驱动互相对视、轻微弹性贴贴/弹开微动画、
//   2–3 秒自动淡出的一问一答克制短气泡，以及另一方思考/喂票/出回复时的竖耳探头反应。
// 设计初心：在不干扰看盘与现有拖喂/置顶回复卡/观点分歧条的前提下，赋予多宠日常陪伴的鲜活感。
// 数据源与口径：实时坐标取自各实例 model.x/model.y 与 DOLL_W/DOLL_H；人设语气取自 seat.style_profile/skinId；
//   所有气泡严格遵守全局 4 分钟冷却、pointer-events: none、任意拖拽或开菜单即刻暂停收起。
// 上下游调用：由 companion_frames.js 渲染样式与微气泡，由 companion_overlay.js 挂接实例集合与事件通知。
import { esc } from '../../../web/shared/format.js';
import { DOLL_H, DOLL_W } from './companion_physics.js?v=0.9.2';

export const SOCIAL_PROXIMITY_PX = 160;
export const SOCIAL_ANIM_COOLDOWN_MS = 18 * 1000;
export const SOCIAL_CHAT_COOLDOWN_MS = 4 * 60 * 1000;
export const SOCIAL_BUBBLE_MS = 2600;
export const SOCIAL_REPLY_DELAY_MS = 900;
export const SOCIAL_FADE_MS = 240;
export const SOCIAL_ANIM_MS = 460;
export const SOCIAL_TICK_MS = 5000;

const BUSY_POSES = new Set(['THINKING', 'SESSION_LOST', 'SLEEPING']);
const TONE_BY_SKIN = Object.freeze({
  glm: 'sharp',
  grok: 'sharp',
  claude: 'steady',
  gpt: 'steady',
  kimi: 'steady',
  gemini: 'lively',
  whale: 'lively',
  qwen: 'lively',
});

// 一问一答短句池：按发起者/应答者语气配对，简短克制不抢戏
const DIALOGUE_PAIRS = Object.freeze({
  sharp: Object.freeze([
    Object.freeze({ q: '盘口动了，盯紧点！', a: { sharp: '早就瞄着呢，别急', steady: '先看承接，不追高', lively: '收到，一起看节奏～' } }),
    Object.freeze({ q: '拉这么急别手痒啊', a: { sharp: '忍住了，等回踩再说', steady: '宁可踏空，绝不追高', lively: '稳住稳住，管住手！' } }),
    Object.freeze({ q: '今天主线有点磨人', a: { sharp: '分歧才出真龙呢', steady: '没量就多看少动', lively: '正好喝口水歇会儿～' } }),
  ]),
  steady: Object.freeze([
    Object.freeze({ q: '1R 防线都核好了？', a: { sharp: '早锁死了，放心盯盘', steady: '纪律在线，稳得很', lively: '画稳啦，安心看盘～' } }),
    Object.freeze({ q: '震荡市别频繁出手', a: { sharp: '懂，等放量那一下', steady: '对，空仓也是策略', lively: '乖乖蹲草等信号～' } }),
    Object.freeze({ q: '这波缩量有点催眠', a: { sharp: '越闷越要防突然变盘', steady: '耐心也是硬实力', lively: '互相监督别打盹呀' } }),
  ]),
  lively: Object.freeze([
    Object.freeze({ q: '嘿，今天看哪条主线？', a: { sharp: '只盯辨识度最高那只', steady: '先看大盘环境定仓位', lively: '顺着主线慢慢看呀～' } }),
    Object.freeze({ q: '靠这么近一起盯盘呀', a: { sharp: '别挡我视线就行哈', steady: '互相提醒，不追高', lively: '贴贴充能，稳住节奏！' } }),
    Object.freeze({ q: '别追高哦，等舒服点位', a: { sharp: '有数，只做确定性买点', steady: '同意，盈亏比优先', lively: '记牢啦，绝不手痒～' } }),
  ]),
});

const EVENT_REACTIONS = Object.freeze({
  thinking: Object.freeze({
    sharp: ['开动脑筋了？我也瞄一眼', '让我看看你盯上哪只了'],
    steady: ['认真研判中，先不打扰', '先稳住节奏，等你结论'],
    lively: ['在思考盘面呀，竖耳旁听～', '探头看看在分析哪只票～'],
  }),
  feed: Object.freeze({
    sharp: ['哇，投喂新票了？分我瞧瞧', '有新标的？快看看身位'],
    steady: ['收到新票了，先查风险再看点位', '投喂到账，注意 1R 空间'],
    lively: ['投喂小鱼干啦！我也探头看～', '新票来啦，一起参谋一下～'],
  }),
  reply: Object.freeze({
    sharp: ['结论挺干脆，记在小本本上', '观点收到，我去核一眼分时'],
    steady: ['拆解很清晰，按纪律执行就好', '结论稳妥，守好防线最关键'],
    lively: ['分析出炉啦，辛苦小伙伴～', '点个赞，节奏拿捏得挺稳！'],
  }),
});

export const COMPANION_SOCIAL_CSS = `
@keyframes aaCpSocialNuzzle{0%{transform:translateX(0) scale(1)}36%{transform:translateX(calc(var(--aa-face,1) * 5px)) translateY(-2px) scale(1.04,.97)}70%{transform:translateX(calc(var(--aa-face,1) * -3px)) scale(.98,1.03)}100%{transform:translateX(0) scale(1)}}
@keyframes aaCpSocialPerk{0%{transform:translateY(0) scale(1)}38%{transform:translateY(-5px) scale(1.03,1.06)}72%{transform:translateY(1px) scale(1.01,.98)}100%{transform:translateY(0) scale(1)}}
.aa-cp-layer.is-social-nuzzle .aa-cp-doll:not(.is-grabbed) .aa-cp-stage{animation:aaCpSocialNuzzle calc(var(--fx-base) * 2) var(--ease-out)}
.aa-cp-layer.is-social-perk .aa-cp-doll:not(.is-grabbed) .aa-cp-stage{animation:aaCpSocialPerk calc(var(--fx-base) * 2) var(--ease-out)}
.aa-cp-social{position:absolute;bottom:calc(100% + 6px);right:0;width:max-content;max-width:214px;padding:4px 9px;border-radius:var(--radius-pill);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 10%,var(--card));border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 46%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg-strong);font-size:0.68rem;line-height:1.35;display:inline-flex;align-items:center;gap:4px;pointer-events:none;user-select:none;opacity:1;transition:opacity var(--fx-slow) var(--ease-standard),transform var(--fx-slow) var(--ease-standard);animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-social.is-fading{opacity:0;transform:translateY(-3px)}
.aa-cp-layer.is-pop-right .aa-cp-social{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-social{bottom:auto;top:calc(100% + 6px)}
html[data-userfx="off"] .aa-cp-social,html[data-userfx="off"] .aa-cp-layer.is-social-nuzzle .aa-cp-doll .aa-cp-stage,html[data-userfx="off"] .aa-cp-layer.is-social-perk .aa-cp-doll .aa-cp-stage{animation:none!important;transition:none!important}
@media (prefers-reduced-motion: reduce){.aa-cp-social,.aa-cp-layer.is-social-nuzzle .aa-cp-doll .aa-cp-stage,.aa-cp-layer.is-social-perk .aa-cp-doll .aa-cp-stage{animation:none!important;transition:none!important}}
`;

function modelOf(pet) {
  return pet?.model && typeof pet.model === 'object' ? pet.model : (pet || {});
}

export function getPetCenter(pet) {
  const m = modelOf(pet);
  return { cx: (Number(m.x) || 0) + DOLL_W * 0.5, cy: (Number(m.y) || 0) + DOLL_H * 0.5 };
}

export function computePetDistance(petA, petB) {
  const a = getPetCenter(petA);
  const b = getPetCenter(petB);
  return Math.hypot(a.cx - b.cx, a.cy - b.cy);
}

export function resolvePersonaTone(pet) {
  const m = modelOf(pet);
  const skin = String(m.skinId || m.snapshot?.seat?.chibi_skin || '').trim().toLowerCase();
  const style = String(m.snapshot?.seat?.style_profile || '').trim().toLowerCase();
  if (style.includes('short') || style.includes('aggr') || style.includes('sniper') || style.includes('momentum')) return 'sharp';
  if (style.includes('conserv') || style.includes('value') || style.includes('defen') || style.includes('steady')) return 'steady';
  return TONE_BY_SKIN[skin] || 'lively';
}

export function isPetIdleForSocial(pet) {
  if (!pet) return false;
  if (pet.getElement?.()?.hidden) return false;
  const m = modelOf(pet);
  if (!m.snapshot?.has_seats || !m.snapshot?.seat) return false;
  if (m.sleepingEar || m.grabbed || m.airborne || m.feedHover || m.feedFreeze) return false;
  if (m.menuMode || m.menuOpen) return false;
  if (m.hasPinnedCard || m.pendingAsk || m.asking || m.localHints?.awaitingAsk) return false;
  if (m.activeBubble || m.scoreSignal) return false;
  if (m.snapshot?.companion?.clash?.has_clash) return false;
  const poseState = String(m.pose?.state || m.snapshot?.companion?.pose_state || '').toUpperCase();
  if (BUSY_POSES.has(poseState)) return false;
  return true;
}

export function hasAnyPetBlockingSocial(pets) {
  if (!Array.isArray(pets)) return false;
  for (const pet of pets) {
    const m = modelOf(pet);
    if (m.grabbed || m.menuMode || m.menuOpen || m.feedHover || m.feedFreeze) return true;
  }
  return false;
}

export function findClosestIdlePair(pets, thresholdPx = SOCIAL_PROXIMITY_PX) {
  if (!Array.isArray(pets) || pets.length < 2) return null;
  if (hasAnyPetBlockingSocial(pets)) return null;
  const limit = Number(thresholdPx) > 0 ? Number(thresholdPx) : SOCIAL_PROXIMITY_PX;
  let best = null;
  for (let i = 0; i < pets.length; i += 1) {
    if (!isPetIdleForSocial(pets[i])) continue;
    for (let j = i + 1; j < pets.length; j += 1) {
      if (!isPetIdleForSocial(pets[j])) continue;
      const dist = computePetDistance(pets[i], pets[j]);
      if (dist < limit && (!best || dist < best.dist)) {
        best = { a: pets[i], b: pets[j], dist };
      }
    }
  }
  return best;
}

export function pickSocialDialogue(petA, petB, seq = 0) {
  const toneA = resolvePersonaTone(petA);
  const toneB = resolvePersonaTone(petB);
  const pool = DIALOGUE_PAIRS[toneA] || DIALOGUE_PAIRS.lively;
  const item = pool[Math.abs(Number(seq) || 0) % pool.length];
  const reply = item.a[toneB] || item.a.lively;
  return { iconA: '💬', textA: item.q, iconB: '✨', textB: reply, toneA, toneB };
}

export function pickEventReaction(watcherPet, eventKind, seq = 0) {
  const kind = EVENT_REACTIONS[eventKind] ? eventKind : 'thinking';
  const tone = resolvePersonaTone(watcherPet);
  const pool = EVENT_REACTIONS[kind][tone] || EVENT_REACTIONS[kind].lively;
  const text = pool[Math.abs(Number(seq) || 0) % pool.length];
  const icon = kind === 'feed' ? '🐟' : (kind === 'reply' ? '✨' : '👀');
  return { icon, text, tone, kind };
}

export function renderSocialBubbleHtml(bub, tcCls = '') {
  if (!bub || !bub.text) return '';
  const fadeCls = bub.fading ? ' is-fading' : '';
  return `<div class="aa-cp-social ${tcCls}${fadeCls}" role="status" aria-live="polite" data-cp-social-id="${esc(bub.id || '')}"><span aria-hidden="true">${esc(bub.icon || '💬')}</span><span>${esc(bub.text)}</span></div>`;
}

export function createCompanionSocialController(cfg = {}) {
  const doc = cfg.doc !== undefined ? cfg.doc : (typeof document !== 'undefined' ? document : null);
  const nowFn = cfg.nowFn || (() => Date.now());
  const setTimer = cfg.setTimer || ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = cfg.clearTimer || ((id) => clearTimeout(id));
  const getPets = cfg.getPets || (() => []);
  const isEnabled = cfg.isEnabled || (() => true);
  const isFeedDragActive = cfg.isFeedDragActive || (() => false);
  const proximityPx = Number(cfg.proximityPx) > 0 ? Number(cfg.proximityPx) : SOCIAL_PROXIMITY_PX;
  const animCooldownMs = Number(cfg.animCooldownMs) >= 0 ? Number(cfg.animCooldownMs) : SOCIAL_ANIM_COOLDOWN_MS;
  const chatCooldownMs = Number(cfg.chatCooldownMs) >= 0 ? Number(cfg.chatCooldownMs) : SOCIAL_CHAT_COOLDOWN_MS;
  const bubbleMs = Number(cfg.bubbleMs) > 0 ? Number(cfg.bubbleMs) : SOCIAL_BUBBLE_MS;
  const replyDelayMs = Number(cfg.replyDelayMs) >= 0 ? Number(cfg.replyDelayMs) : SOCIAL_REPLY_DELAY_MS;
  const animMs = Number(cfg.animMs) > 0 ? Number(cfg.animMs) : SOCIAL_ANIM_MS;
  const tickMs = Number(cfg.tickMs) >= 0 ? Number(cfg.tickMs) : SOCIAL_TICK_MS;
  const chatChance = Number.isFinite(Number(cfg.chatChance)) ? Number(cfg.chatChance) : 0.65;
  const randomFn = cfg.randomFn || (() => Math.random());

  let destroyed = false;
  let seq = 0;
  let lastAnimAt = 0;
  let lastChatAt = 0;
  let tickTimer = null;
  const activeTimers = new Set();
  const petStates = new Map();

  function trackTimer(fn, ms) {
    const id = setTimer(() => {
      activeTimers.delete(id);
      if (!destroyed) fn();
    }, ms);
    activeTimers.add(id);
    return id;
  }

  function clearAllActiveTimers() {
    for (const id of activeTimers) clearTimer(id);
    activeTimers.clear();
  }

  function applyPetSocial(pet, patch) {
    if (!pet?.agentId) return;
    const prev = petStates.get(pet.agentId) || { bubble: null, anim: '' };
    const next = {
      bubble: patch.bubble !== undefined ? patch.bubble : prev.bubble,
      anim: patch.anim !== undefined ? patch.anim : prev.anim,
    };
    if (!next.bubble && !next.anim) petStates.delete(pet.agentId);
    else petStates.set(pet.agentId, next);
    pet.setSocialState?.(next);
  }

  function clearAllSocial() {
    clearAllActiveTimers();
    const pets = getPets();
    for (const pet of pets) {
      if (petStates.has(pet.agentId) || pet.model?.socialBubble || pet.model?.socialAnim) {
        pet.setSocialState?.({ bubble: null, anim: '' });
      }
    }
    petStates.clear();
  }

  function faceEachOther(petA, petB) {
    const ca = getPetCenter(petA);
    const cb = getPetCenter(petB);
    petA.facePoint?.(cb.cx, cb.cy);
    petB.facePoint?.(ca.cx, ca.cy);
  }

  function playAnim(pet, animName) {
    applyPetSocial(pet, { anim: animName });
    trackTimer(() => {
      if (petStates.get(pet.agentId)?.anim === animName) applyPetSocial(pet, { anim: '' });
    }, animMs);
  }

  function showTimedBubble(pet, bubbleSpec) {
    const id = `soc_${++seq}`;
    const bub = { id, icon: bubbleSpec.icon, text: bubbleSpec.text, fading: false };
    applyPetSocial(pet, { bubble: bub });
    const fadeDelay = Math.max(0, bubbleMs - SOCIAL_FADE_MS);
    if (fadeDelay > 0 && fadeDelay < bubbleMs) {
      trackTimer(() => {
        const cur = petStates.get(pet.agentId);
        if (cur?.bubble?.id === id) applyPetSocial(pet, { bubble: { ...cur.bubble, fading: true } });
      }, fadeDelay);
    }
    trackTimer(() => {
      const cur = petStates.get(pet.agentId);
      if (cur?.bubble?.id === id) applyPetSocial(pet, { bubble: null });
    }, bubbleMs);
    return id;
  }

  function canStartChat(nowMs) {
    return lastChatAt === 0 || (nowMs - lastChatAt) >= chatCooldownMs;
  }

  function canStartAnim(nowMs) {
    return lastAnimAt === 0 || (nowMs - lastAnimAt) >= animCooldownMs;
  }

  function checkProximity(forceChat = false) {
    if (destroyed || !isEnabled() || isFeedDragActive() || doc?.visibilityState === 'hidden') return null;
    const pets = getPets();
    if (pets.length < 2) return null;
    if (hasAnyPetBlockingSocial(pets)) {
      if (petStates.size > 0) clearAllSocial();
      return null;
    }
    const nowMs = nowFn();
    if (!canStartAnim(nowMs)) return null;
    const pair = findClosestIdlePair(pets, proximityPx);
    if (!pair) return null;

    const { a, b, dist } = pair;
    lastAnimAt = nowMs;
    faceEachOther(a, b);
    playAnim(a, 'nuzzle');
    playAnim(b, 'nuzzle');

    let chatted = false;
    if (canStartChat(nowMs) && (forceChat || randomFn() <= chatChance)) {
      lastChatAt = nowMs;
      chatted = true;
      const dlg = pickSocialDialogue(a, b, seq);
      showTimedBubble(a, { icon: dlg.iconA, text: dlg.textA });
      trackTimer(() => {
        const livePets = getPets();
        if (destroyed || !isEnabled() || isFeedDragActive() || hasAnyPetBlockingSocial(livePets)) return;
        if (!isPetIdleForSocial(b)) return;
        showTimedBubble(b, { icon: dlg.iconB, text: dlg.textB });
      }, replyDelayMs);
    }
    return { pair: [a.agentId, b.agentId], dist, chatted };
  }

  function handlePetEvent(actorId, eventKind, opts = {}) {
    if (destroyed || !isEnabled() || isFeedDragActive() || doc?.visibilityState === 'hidden') return null;
    const pets = getPets();
    if (pets.length < 2) return null;
    const actor = pets.find((p) => p.agentId === actorId);
    if (!actor) return null;
    // 任意宠物被拖拽时立刻抑制；非喂票场景下任意右键菜单打开亦抑制
    for (const p of pets) {
      const m = modelOf(p);
      if (m.grabbed) { clearAllSocial(); return null; }
      if ((m.menuMode || m.menuOpen) && !(eventKind === 'feed' && p.agentId === actorId)) {
        clearAllSocial(); return null;
      }
    }
    const nowMs = nowFn();
    if (!opts.ignoreAnimCooldown && !canStartAnim(nowMs)) return null;

    let watcher = null;
    let bestDist = Infinity;
    for (const p of pets) {
      if (p.agentId === actorId || !isPetIdleForSocial(p)) continue;
      const d = computePetDistance(actor, p);
      if (d < bestDist) { bestDist = d; watcher = p; }
    }
    if (!watcher) return null;

    lastAnimAt = nowMs;
    const ac = getPetCenter(actor);
    watcher.facePoint?.(ac.cx, ac.cy);
    playAnim(watcher, 'perk');

    let chatted = false;
    if (canStartChat(nowMs)) {
      lastChatAt = nowMs;
      chatted = true;
      const rx = pickEventReaction(watcher, eventKind, seq);
      showTimedBubble(watcher, { icon: rx.icon, text: rx.text });
    }
    return { actorId, watcherId: watcher.agentId, eventKind, chatted };
  }

  function interrupt() {
    clearAllSocial();
  }

  function scheduleTick() {
    if (destroyed || tickMs <= 0 || tickTimer || !isEnabled()) return;
    tickTimer = setTimer(() => {
      tickTimer = null;
      if (!destroyed) {
        checkProximity(false);
        scheduleTick();
      }
    }, tickMs);
  }

  function destroy() {
    destroyed = true;
    if (tickTimer) { clearTimer(tickTimer); tickTimer = null; }
    clearAllSocial();
  }

  return {
    checkProximity,
    handlePetEvent,
    interrupt,
    scheduleTick,
    destroy,
    getState: () => ({
      lastAnimAt,
      lastChatAt,
      activeCount: petStates.size,
      petStates: Object.fromEntries(Array.from(petStates.entries()).map(([k, v]) => [k, { ...v }])),
    }),
  };
}
