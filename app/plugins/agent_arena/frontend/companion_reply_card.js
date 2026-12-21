// app/plugins/agent_arena/frontend/companion_reply_card.js · 主动唤起常驻回复卡片（进度态 → 常驻结论卡，不自动消失，点关闭才收起）
import { esc } from '../../../web/shared/format.js';
import { renderPetAvatarImg } from './companion_sprites.js?v=0.9.1';

const RECENT_COLD_RESTORE_MS = 20 * 60 * 1000;
export const CLIENT_ASK_TIMEOUT_MS = 105 * 1000;

export const COMPANION_REPLY_CARD_CSS = `
.aa-cp-rc{position:absolute;bottom:calc(100% + 8px);right:0;width:min(336px,calc(100vw - 24px));padding:11px 12px 10px;border-radius:var(--radius-lg,var(--radius-md));background:var(--card);border:1px solid color-mix(in srgb,var(--aa-pet-c,var(--accent)) 48%,var(--line));box-shadow:var(--shadow-pop),var(--card-hairline);color:var(--fg);font-size:0.74rem;line-height:1.5;display:flex;flex-direction:column;gap:8px;user-select:text;animation:aaCpPopIn var(--fx-fast) var(--ease-out)}
.aa-cp-rc.is-warn{border-color:color-mix(in srgb,var(--warn) 56%,var(--line))}
.aa-cp-layer.is-pop-right .aa-cp-rc{right:auto;left:0}
.aa-cp-layer.is-pop-below .aa-cp-rc{bottom:auto;top:calc(100% + 8px)}
.aa-cp-rc-hd{display:flex;align-items:center;gap:6px;flex-wrap:wrap;user-select:none}
.aa-cp-rc-title{font-weight:700;color:var(--fg-strong);font-size:0.78rem}
.aa-cp-rc-time{font-family:var(--font-mono);font-size:0.65rem;color:var(--dim)}
.aa-cp-rc-x{margin-left:auto;width:22px;height:22px;padding:0;border:1px solid transparent;border-radius:var(--radius-sm);background:transparent;color:var(--dim);display:inline-flex;align-items:center;justify-content:center;cursor:pointer;font-size:0.74rem;transition:background var(--fx-fast) var(--ease-standard),color var(--fx-fast) var(--ease-standard),border-color var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.aa-cp-rc-x:hover{background:var(--card2);border-color:var(--line-soft);color:var(--fg-strong)}
.aa-cp-rc-x:active{transform:scale(.93)}
.aa-cp-rc-body{max-height:252px;overflow-y:auto;padding:8px 10px;border-radius:var(--radius-sm);background:color-mix(in srgb,var(--aa-pet-c,var(--accent)) 6%,var(--card2));border:1px solid var(--line-soft);color:var(--fg);display:flex;flex-direction:column;gap:5px;word-break:break-word}
.aa-cp-rc.is-pending .aa-cp-rc-body{user-select:none;color:var(--dim)}
.aa-cp-rc-p{margin:0;line-height:1.52}
.aa-cp-rc-li{margin:0;padding-left:11px;position:relative;line-height:1.52}
.aa-cp-rc-li::before{content:'•';position:absolute;left:1px;color:var(--aa-pet-c,var(--accent));font-weight:700}
.aa-cp-rc-body strong{color:var(--fg-strong);font-weight:700}
.aa-cp-rc-step{display:flex;align-items:center;gap:6px;font-size:0.71rem;color:var(--fg-strong);font-weight:600}
.aa-cp-rc-pulse{width:7px;height:7px;border-radius:50%;background:var(--accent-solid,var(--accent));flex:0 0 auto;animation:aaCpPulseDot 1100ms ease-in-out infinite}
.aa-cp-rc-ft{display:flex;align-items:center;justify-content:space-between;gap:6px;user-select:none}
.aa-cp-rc-hint{font-size:0.65rem;color:var(--dim)}
.aa-cp-rc-acts{display:inline-flex;align-items:center;gap:5px;margin-left:auto}
.aa-cp-rc-x:focus-visible{outline:2px solid var(--accent);outline-offset:1px;box-shadow:var(--focus-ring)}
`;

function parseShanghaiMs(raw) {
  const s = String(raw || '').trim();
  if (!s) return NaN;
  const iso = s.includes('T') ? s.slice(0, 19) : s.slice(0, 19).replace(' ', 'T');
  const ms = Date.parse(`${iso}+08:00`);
  return Number.isFinite(ms) ? ms : NaN;
}

function formatInlineBoldAndCode(rawLine) {
  const safe = esc(rawLine);
  return safe
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<strong>$1</strong>');
}

export function formatReplyCardBodyHtml(replyText) {
  const raw = String(replyText || '').replace(/\r\n/g, '\n').trim();
  if (!raw) return '<p class="aa-cp-rc-p">（本轮未返回文本内容）</p>';
  const lines = raw.split('\n').map((l) => l.trim()).filter(Boolean);
  const blocks = lines.map((line) => {
    const cleanHead = line.replace(/^#{1,4}\s+/, '');
    const bulletMatch = cleanHead.match(/^(?:[-*•]|\d+[.)、])\s*(.+)$/);
    if (bulletMatch) {
      return `<div class="aa-cp-rc-li">${formatInlineBoldAndCode(bulletMatch[1])}</div>`;
    }
    return `<p class="aa-cp-rc-p">${formatInlineBoldAndCode(cleanHead)}</p>`;
  });
  return blocks.join('');
}

export function derivePinnedAskCard(model, nowMs = Date.now()) {
  if (!model) return null;
  const comp = model.snapshot?.companion || {};
  const lastAsk = comp.last_ask && typeof comp.last_ask === 'object' ? comp.last_ask : null;
  const pend = model.pendingAsk && typeof model.pendingAsk === 'object' ? model.pendingAsk : null;

  // 若本地刚发起新一轮提问且后端尚未刷新到该 req_id，优先使用 pend，防止被旧已关/已答卡片覆盖
  const pendIsNewer = Boolean(pend && (!lastAsk || pend.reqId === 'pending_local' || (pend.reqId && String(lastAsk.req_id || '') !== pend.reqId)));
  const effLast = pendIsNewer ? null : lastAsk;
  const src = effLast || pend;
  if (!src) return null;
  const pKind = String(src.prompt_kind || src.promptKind || '').toLowerCase();
  if (pKind === 'campaign_wake') return null;

  const reqId = String(effLast?.req_id || pend?.reqId || '').trim();
  if (!reqId || (model.dismissedAskId && reqId === model.dismissedAskId)) return null;

  const status = String(effLast?.status || (pend ? 'QUEUED' : '')).toUpperCase();
  const isTracked = Boolean((pend && (!pend.reqId || pend.reqId === reqId)) || (model.trackedAskId && model.trackedAskId === reqId));

  if (!isTracked) {
    const refMs = parseShanghaiMs(effLast?.answered_at || effLast?.updated_at || effLast?.queued_at);
    const freshEnough = Number.isFinite(refMs) && Math.abs(nowMs - refMs) <= RECENT_COLD_RESTORE_MS;
    if (['FAILED', 'TIMEOUT', 'LOST'].includes(status)) return null;
    if (status === 'ANSWERED' && !freshEnough) return null;
    if (['QUEUED', 'BUSY_RETRY', 'DELIVERED'].includes(status) && !freshEnough) return null;
  }

  const tsCode = String(effLast?.ts_code ?? pend?.tsCode ?? '').trim();
  const stockName = String(effLast?.stock_name ?? pend?.stockName ?? '').trim();
  const topicLabel = tsCode ? (stockName || tsCode) : '大盘与持仓';
  const timeHm = String(effLast?.answered_at || effLast?.updated_at || effLast?.queued_at || '').slice(11, 16);

  if (status === 'ANSWERED') {
    return {
      reqId, phase: 'answered', tsCode, stockName, topicLabel, timeHm,
      replyText: String(effLast?.reply_text || effLast?.feedback || '').trim(),
    };
  }

  // 客户端超时/离线兜底：防止 :8819 网关未启动或宕机时卡片永久转圈
  if (['QUEUED', 'BUSY_RETRY', 'DELIVERED'].includes(status)) {
    const startMs = Number(pend?.startedAtMs) || parseShanghaiMs(effLast?.queued_at || effLast?.delivered_at || effLast?.updated_at);
    const waitMs = Number.isFinite(startMs) ? (nowMs - startMs) : 0;
    const gwOffline = comp.gateway_online === false;
    if ((gwOffline && status === 'QUEUED' && waitMs >= 12000) || waitMs >= CLIENT_ASK_TIMEOUT_MS) {
      const errTxt = gwOffline
        ? (comp.gateway_hint || '后台伴侣网关 (:8819) 未运行，请先启动网关后再点击重试。')
        : '等待后台会话回复超时（>105 秒），后台会话可能繁忙或网关已断开，可点击重试。';
      return { reqId, phase: 'error', isLost: false, isTimeout: true, tsCode, stockName, topicLabel, timeHm, errorText: errTxt };
    }
  }

  if (['FAILED', 'TIMEOUT', 'LOST'].includes(status)) {
    return {
      reqId, phase: 'error', isLost: status === 'LOST', tsCode, stockName, topicLabel, timeHm,
      errorText: String(effLast?.feedback || effLast?.reply_text || '本次唤醒未能获取回复，请稍后重试。').trim(),
    };
  }

  const bub = comp.latest_bubble;
  const startSeq = Number(pend?.startEventSeq || 0);
  const liveToolStep = (bub && bub.event_type === 'TOOL_SCAN' && Number(bub.seq || 0) > startSeq)
    ? String(bub.text || '').trim()
    : '';
  const waitText = liveToolStep || String(effLast?.feedback || pend?.feedback || '正在读取真实盘面数据…').trim();

  return { reqId, phase: 'pending', tsCode, stockName, topicLabel, timeHm, waitText };
}

export function renderPinnedAskCardHtml(card, seat, skinId, tcCls) {
  if (!card || !seat) return '';
  const avHtml = renderPetAvatarImg(skinId, { size: 20, avatar: seat?.avatar, themeColor: seat?.theme_color });
  const targetChip = card.tsCode
    ? `<button type="button" class="aa-cp-stk" data-cp-act="open-kline" data-cp-code="${esc(card.tsCode)}" data-cp-name="${esc(card.stockName || '')}">${esc(card.topicLabel)}</button>`
    : `<span class="aa-cp-pill is-accent">${esc(card.topicLabel)}</span>`;
  const timeHtml = card.timeHm ? `<span class="aa-cp-rc-time">${esc(card.timeHm)}</span>` : '';
  const closeBtn = `<button type="button" class="aa-cp-rc-x" data-cp-act="dismiss-reply-card" data-cp-req-id="${esc(card.reqId)}" title="关闭卡片" aria-label="关闭回复卡片">✕</button>`;

  if (card.phase === 'pending') {
    return `<div class="aa-cp-rc is-pending ${tcCls}" role="status" data-cp-reply-card="${esc(card.reqId)}"><div class="aa-cp-rc-hd">${avHtml}<span class="aa-cp-rc-title">${esc(seat.name)}</span>${targetChip}${closeBtn}</div><div class="aa-cp-rc-body"><div class="aa-cp-rc-step"><span class="aa-cp-rc-pulse" aria-hidden="true"></span><span>正在研判盘面…</span></div><p class="aa-cp-rc-p">${esc(card.waitText)}</p></div><div class="aa-cp-rc-ft"><span class="aa-cp-rc-hint">生成完毕将自动留卡展示</span></div></div>`;
  }

  if (card.phase === 'error') {
    const resumeBtn = card.isLost ? '<button type="button" class="aa-cp-btn is-mini is-warn" data-cp-act="copy-resume">复制接续</button>' : '';
    const retryBtn = !card.isLost ? `<button type="button" class="aa-cp-btn is-mini is-primary" data-cp-act="retry-ask" data-cp-req-id="${esc(card.reqId)}">重试</button>` : '';
    return `<div class="aa-cp-rc is-warn ${tcCls}" role="alert" data-cp-reply-card="${esc(card.reqId)}"><div class="aa-cp-rc-hd">${avHtml}<span class="aa-cp-rc-title">${esc(seat.name)}</span>${targetChip}${timeHtml}${closeBtn}</div><div class="aa-cp-rc-body"><p class="aa-cp-rc-p">⚠️ ${esc(card.errorText)}</p></div><div class="aa-cp-rc-ft"><span class="aa-cp-rc-hint">可重试或关闭</span><span class="aa-cp-rc-acts">${resumeBtn}${retryBtn}<button type="button" class="aa-cp-btn is-mini" data-cp-act="dismiss-reply-card" data-cp-req-id="${esc(card.reqId)}">关闭</button></span></div></div>`;
  }

  return `<div class="aa-cp-rc is-answered ${tcCls}" role="region" aria-label="${esc(seat.name)} 参谋回复" data-cp-reply-card="${esc(card.reqId)}"><div class="aa-cp-rc-hd">${avHtml}<span class="aa-cp-rc-title">${esc(seat.name)}</span>${targetChip}${timeHtml}${closeBtn}</div><div class="aa-cp-rc-body">${formatReplyCardBodyHtml(card.replyText)}</div><div class="aa-cp-rc-ft"><span class="aa-cp-rc-hint">常驻卡片 · 点击收起才关闭</span><span class="aa-cp-rc-acts"><button type="button" class="aa-cp-btn is-mini" data-cp-act="reopen-watch">继续追问</button><button type="button" class="aa-cp-btn is-mini is-primary" data-cp-act="dismiss-reply-card" data-cp-req-id="${esc(card.reqId)}">知道了</button></span></div></div>`;
}
