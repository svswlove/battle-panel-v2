// 极简随手问 AI 右侧 Dock 抽屉（零初始 DOM、SSE 流式、无 API 一键复制、零侵入）
import { esc } from './shared/format.js';

const FALLBACK_PROMPTS = [
  { id: 'stock_quick', scope: 'stock', title: '⚡ 一眼体检', default: true, requires_holding: false },
  { id: 'stock_deep', scope: 'stock', title: '📊 深度诊断', default: false, requires_holding: false },
  { id: 'stock_risk', scope: 'stock', title: '🚨 排雷与异动归因', default: false, requires_holding: false },
  { id: 'stock_holding', scope: 'stock', title: '🛡 持仓处置剧本', default: false, requires_holding: true },
  { id: 'sector_quick', scope: 'sector', title: '🧭 板块主线与虚正体检', default: true, requires_holding: false },
  { id: 'news_impact', scope: 'news', title: '⚡ 快讯影响分析', default: true, requires_holding: false },
  { id: 'news_chain', scope: 'news', title: '🔗 受益链与预期差', default: false, requires_holding: false },
];
const code6Of = (raw) => (/(\d{6})/.exec(String(raw || '')) || [])[1] || '';

async function copyClip(text) {
  const s = String(text || '');
  if (!s) return false;
  try { if (navigator.clipboard?.writeText) { await navigator.clipboard.writeText(s); return true; } } catch {}
  try {
    const ta = Object.assign(document.createElement('textarea'), { value: s });
    ta.setAttribute('readonly', ''); Object.assign(ta.style, { position: 'fixed', left: '-9999px' });
    document.body.append(ta); ta.select();
    const ok = document.execCommand('copy');
    ta.remove(); return !!ok;
  } catch { return false; }
}

function linkEntities(html, entities) {
  if (!html || !Array.isArray(entities) || !entities.length) return html;
  let out = html;
  const seen = new Set();
  for (const ent of entities) {
    if (!ent?.code || !ent.code6 || seen.has(ent.code6)) continue;
    seen.add(ent.code6);
    const chip = `<button type="button" class="aid-stk" data-open-kline="${esc(ent.code)}" data-open-name="${esc(ent.name || ent.code)}">${esc(ent.name ? `${ent.name} ${ent.code6}` : ent.code)}</button>`;
    out = out.replace(new RegExp(`(?<![0-9A-Za-z="])(${ent.code6}(?:\\.(?:SH|SZ|BJ))?)(?![0-9A-Za-z"])`, 'g'), chip);
  }
  return out;
}

function renderSafeMarkdown(rawText, entities) {
  const parts = [];
  let inList = false;
  const closeList = () => { if (inList) { parts.push('</ul>'); inList = false; } };
  const fmtInline = (s) => linkEntities(
    s.replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>'),
    entities,
  );
  for (const ln of esc(String(rawText || '')).split(/\r?\n/)) {
    const t = ln.trim();
    if (!t) { closeList(); continue; }
    const hm = /^(#{1,4})\s+(.+)$/.exec(t);
    if (hm) { closeList(); const tag = hm[1].length <= 2 ? 'h3' : 'h4'; parts.push(`<${tag}>${fmtInline(hm[2])}</${tag}>`); continue; }
    const lm = /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(t);
    if (lm) { if (!inList) { parts.push('<ul>'); inList = true; } parts.push(`<li>${fmtInline(lm[1])}</li>`); continue; }
    closeList(); parts.push(`<p>${fmtInline(t)}</p>`);
  }
  closeList();
  return `<div class="aid-md">${parts.join('')}</div>`;
}

export function initShellAiDrawer({ openSettings, toast }) {
  const metaState = { prompts: FALLBACK_PROMPTS.slice(), holdings: new Set(), configured: false, model: '', loaded: false };
  let root = null, els = null, abortCtrl = null, streaming = false, curReq = null, curEntities = [], turns = [], rafId = 0;

  async function refreshMeta() {
    try {
      const res = await fetch('/api/ai/ask/prompts', { headers: { Accept: 'application/json' }, cache: 'no-store' });
      const data = res.ok ? await res.json() : null;
      if (!data || data.ok === false) return;
      if (Array.isArray(data.prompts) && data.prompts.length) metaState.prompts = data.prompts;
      metaState.holdings = new Set((data.holding_codes || []).map(code6Of).filter(Boolean));
      metaState.configured = !!data.configured; metaState.model = String(data.model || ''); metaState.loaded = true;
    } catch {}
  }

  const getMenuMeta = () => ({
    isHolding: (code) => { const c6 = code6Of(code); return !!c6 && metaState.holdings.has(c6); },
    getPrompts: (scope) => metaState.prompts.filter((p) => p && p.scope === (scope || 'stock')),
  });
  const syncControls = () => { if (els) { els.btnStop.hidden = !streaming; els.btnSend.disabled = streaming; els.inp.disabled = streaming; } };
  const stopStream = () => { try { abortCtrl?.abort(); } catch {} abortCtrl = null; streaming = false; syncControls(); };
  const close = () => { stopStream(); if (root) root.hidden = true; document.documentElement.removeAttribute('data-ai-dock'); };

  function renderTurnsNow() {
    rafId = 0;
    if (!els) return;
    els.body.innerHTML = turns.map((t) => {
      if (t.role === 'user') return `<div class="aid-msg is-user">${esc(t.text)}</div>`;
      if (t.err) {
        const cfgBtn = t.errCode === 'unconfigured' ? '<button type="button" class="aid-btn is-primary" data-aid="settings">⚙ 去配置 API</button>' : '';
        return `<div class="aid-msg is-err"><div>${esc(t.err)}</div><div class="aid-err-ops">${cfgBtn}<button type="button" class="aid-btn" data-aid="copy-prompt">📋 复制含数据提示词</button></div></div>`;
      }
      const think = t.reasoning ? `<details class="aid-think"><summary>思考过程</summary><div class="aid-think-body">${esc(t.reasoning)}</div></details>` : '';
      const body = t.text ? renderSafeMarkdown(t.text, curEntities) : '<div class="aid-status">正在读取面板数据并等待模型回复…</div>';
      return `<div class="aid-msg is-ai">${think}${body}${t.doneMeta ? `<div class="aid-status">${esc(t.doneMeta)}</div>` : ''}</div>`;
    }).join('');
    els.body.scrollTop = els.body.scrollHeight;
  }
  const scheduleRender = () => { if (!rafId) rafId = requestAnimationFrame(renderTurnsNow); };

  function renderPills() {
    if (!els || !curReq) return;
    const list = metaState.prompts.filter((p) => p.scope === curReq.scope);
    const holding = curReq.scope === 'stock' && getMenuMeta().isHolding(curReq.code);
    const ordered = holding ? list.slice().sort((a, b) => (b.requires_holding ? 1 : 0) - (a.requires_holding ? 1 : 0)) : list;
    els.pills.innerHTML = ordered.map((p) => `<button type="button" class="aid-pill${p.id === curReq.promptId ? ' is-on' : ''}" data-aid-prompt="${esc(p.id)}">${esc(p.title)}</button>`).join('');
  }

  const buildRequestBody = (userQuery) => ({
    scope: curReq.scope, prompt_id: curReq.promptId, code: curReq.code || '', name: curReq.name || '',
    uid: curReq.uid || '', fallback_title: curReq.fallbackTitle || '', fallback_text: curReq.fallbackText || '',
    user_query: userQuery || '', history: userQuery ? turns.filter((t) => !t.err && t.text).map((t) => ({ role: t.role, content: t.text })).slice(-6) : [],
  });

  async function copyFullPrompt() {
    if (!curReq) return;
    try {
      const res = await fetch('/api/ai/ask/prompt', { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(buildRequestBody('')) });
      const data = await res.json();
      if (!res.ok || !data || data.ok === false) { toast?.('生成提示词失败：' + (data?.detail || res.status)); return; }
      toast?.((await copyClip(data.prompt_text || '')) ? '✓ 已复制含面板实时数据的完整提示词' : '复制失败，请检查剪贴板权限');
    } catch (e) { toast?.('复制提示词失败：' + (e?.message || String(e))); }
  }

  async function runStream(userQuery) {
    if (!curReq) return;
    stopStream();
    const ctrl = new AbortController();
    abortCtrl = ctrl; streaming = true; syncControls();
    const body = buildRequestBody(userQuery);
    if (userQuery) turns.push({ role: 'user', text: userQuery });
    const aiTurn = { role: 'assistant', text: '', reasoning: '', err: '', errCode: '', doneMeta: '' };
    turns.push(aiTurn); renderTurnsNow();

    try {
      const res = await fetch('/api/ai/ask/stream', { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify(body), signal: ctrl.signal });
      if (!res.ok) {
        let detail = 'HTTP ' + res.status;
        try { const j = await res.json(); if (j?.detail) detail = j.detail; } catch {}
        aiTurn.err = detail; renderTurnsNow(); return;
      }
      if (!res.body?.getReader) { aiTurn.err = '当前浏览器不支持流式读取'; renderTurnsNow(); return; }
      const reader = res.body.getReader(), decoder = new TextDecoder('utf-8');
      let buf = '', evName = 'message';
      const handleEvent = (ev, dataStr) => {
        let obj;
        try { obj = JSON.parse(dataStr); } catch { return; }
        if (ev === 'meta') {
          if (obj.target_label && els) els.title.textContent = obj.target_label;
          if (obj.prompt_title && els) els.sub.textContent = `${obj.prompt_title} · 事实快照 ${obj.context_chars || 0} 字`;
          if (Array.isArray(obj.entities)) curEntities = obj.entities;
        } else if (ev === 'reasoning') { aiTurn.reasoning += String(obj.delta || ''); scheduleRender(); }
        else if (ev === 'delta') { aiTurn.text += String(obj.delta || ''); scheduleRender(); }
        else if (ev === 'done') { aiTurn.doneMeta = [obj.model || '', obj.latency_ms ? `${Math.round(obj.latency_ms / 100) / 10}s` : ''].filter(Boolean).join(' · '); renderTurnsNow(); }
        else if (ev === 'error') { aiTurn.errCode = String(obj.code || 'upstream'); aiTurn.err = String(obj.detail || '调用失败'); renderTurnsNow(); }
      };
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        for (let idx = buf.indexOf('\n'); idx >= 0; idx = buf.indexOf('\n')) {
          const line = buf.slice(0, idx).replace(/\r$/, '');
          buf = buf.slice(idx + 1);
          if (!line) evName = 'message';
          else if (line.startsWith('event:')) evName = line.slice(6).trim();
          else if (line.startsWith('data:')) handleEvent(evName, line.slice(5).trim());
        }
      }
    } catch (e) {
      if (e?.name !== 'AbortError') { aiTurn.err = '连接中断：' + (e?.message || String(e)); renderTurnsNow(); }
    } finally { if (abortCtrl === ctrl) abortCtrl = null; streaming = false; syncControls(); }
  }

  function ensureDrawer() {
    if (root?.isConnected) return root;
    const node = Object.assign(document.createElement('aside'), { id: 'ai-ask-drawer', className: 'ai-ask-drawer', hidden: true });
    node.setAttribute('data-un', '1'); node.setAttribute('aria-label', 'AI 随手问');
    node.innerHTML =
      '<div class="aid-hd"><div class="aid-hd-l"><div class="aid-title" data-aid-el="title">✨ AI 随手问</div><div class="aid-sub" data-aid-el="sub">点击右键或 K 线 AI 按钮即可发起分析</div></div>'
      + '<div class="aid-hd-ops"><button type="button" class="aid-btn" data-aid="copy-prompt" title="复制含实时数据的完整提示词">📋 提示词</button><button type="button" class="aid-btn is-danger" data-aid="stop" hidden>⏹ 停止</button><button type="button" class="aid-btn" data-aid="close" aria-label="关闭">✕</button></div></div>'
      + '<div class="aid-pills" data-aid-el="pills"></div><div class="aid-body" data-aid-el="body"></div>'
      + '<form class="aid-ft" data-aid-el="form"><input type="text" class="aid-inp" data-aid-el="inp" placeholder="继续追问（Enter 发送 · Esc 收起）" autocomplete="off" /><button type="submit" class="aid-btn is-primary" data-aid-el="send">发送</button></form>';
    document.body.append(node);
    const q = (s) => node.querySelector(s);
    els = { title: q('[data-aid-el="title"]'), sub: q('[data-aid-el="sub"]'), pills: q('[data-aid-el="pills"]'), body: q('[data-aid-el="body"]'), form: q('[data-aid-el="form"]'), inp: q('[data-aid-el="inp"]'), btnSend: q('[data-aid-el="send"]'), btnStop: q('[data-aid="stop"]') };
    node.addEventListener('click', (ev) => {
      const btn = ev.target?.closest?.('[data-aid], [data-aid-prompt]');
      if (!btn) return;
      const pid = btn.getAttribute('data-aid-prompt');
      if (pid && curReq) { curReq = { ...curReq, promptId: pid }; turns = []; renderPills(); runStream(''); return; }
      const act = btn.getAttribute('data-aid');
      if (act === 'close') close(); else if (act === 'stop') stopStream(); else if (act === 'copy-prompt') copyFullPrompt(); else if (act === 'settings') openSettings?.();
    });
    els.form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const query = String(els.inp.value || '').trim();
      if (!query || streaming || !curReq) return;
      els.inp.value = ''; runStream(query);
    });
    node.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') { ev.stopPropagation(); if (streaming) stopStream(); else close(); } });
    return (root = node);
  }

  function ask(detail) {
    const d = detail && typeof detail === 'object' ? detail : {};
    const scope = (d.scope === 'news' || d.scope === 'sector') ? d.scope : 'stock';
    const defPrompt = (metaState.prompts.find((p) => p.scope === scope && p.default) || FALLBACK_PROMPTS[0]).id;
    curReq = { scope, promptId: String(d.promptId || defPrompt), code: String(d.code || ''), name: String(d.name || ''), uid: String(d.uid || d.newsUid || ''), fallbackTitle: String(d.fallbackTitle || d.name || ''), fallbackText: String(d.fallbackText || '') };
    curEntities = []; turns = [];
    ensureDrawer(); root.hidden = false; document.documentElement.setAttribute('data-ai-dock', 'open');
    els.title.textContent = curReq.name || curReq.code || '✨ AI 随手问';
    els.sub.textContent = '正在组装面板事实快照…';
    renderPills(); runStream(String(d.userQuery || ''));
  }

  const onAskEv = (ev) => ask(ev?.detail), onRefresh = () => refreshMeta();
  const refreshEvs = ['panel:watchlist-updated', 'panel:real-ledger-updated', 'panel:ai-config-updated'];
  document.addEventListener('panel:ai-ask', onAskEv);
  refreshEvs.forEach((ev) => document.addEventListener(ev, onRefresh));
  setTimeout(refreshMeta, 300);

  return {
    ask, close, getMenuMeta, refreshMeta,
    destroy() {
      close();
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      document.removeEventListener('panel:ai-ask', onAskEv);
      refreshEvs.forEach((ev) => document.removeEventListener(ev, onRefresh));
      root?.remove(); root = els = null;
    },
  };
}
