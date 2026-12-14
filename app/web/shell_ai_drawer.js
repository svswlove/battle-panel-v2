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

function code6Of(raw) {
  const m = /(\d{6})/.exec(String(raw || ''));
  return m ? m[1] : '';
}

async function copyClip(text) {
  const s = String(text || '');
  if (!s) return false;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(s);
      return true;
    }
  } catch (_) { /* 降级 textarea */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = s;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.left = '-9999px';
    document.body.append(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    return !!ok;
  } catch (_) {
    return false;
  }
}

function linkEntities(html, entities) {
  if (!html || !Array.isArray(entities) || !entities.length) return html;
  let out = html;
  const seen = new Set();
  for (let i = 0; i < entities.length; i++) {
    const ent = entities[i];
    if (!ent || !ent.code || !ent.code6 || seen.has(ent.code6)) continue;
    seen.add(ent.code6);
    const chip = '<button type="button" class="aid-stk" data-open-kline="'
      + esc(ent.code) + '" data-open-name="' + esc(ent.name || ent.code) + '">'
      + esc(ent.name ? (ent.name + ' ' + ent.code6) : ent.code) + '</button>';
    const reCode = new RegExp('(?<![0-9A-Za-z="])(' + ent.code6 + '(?:\\.(?:SH|SZ|BJ))?)(?![0-9A-Za-z"])', 'g');
    out = out.replace(reCode, chip);
  }
  return out;
}

function renderSafeMarkdown(rawText, entities) {
  const safe = esc(String(rawText || ''));
  const lines = safe.split(/\r?\n/);
  const parts = [];
  let inList = false;

  const fmtInline = (s) => {
    let t = s;
    t = t.replace(/`([^`]+)`/g, '<code>$1</code>');
    t = t.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    t = t.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    return linkEntities(t, entities);
  };

  for (let i = 0; i < lines.length; i++) {
    const ln = lines[i];
    const trimmed = ln.trim();
    if (!trimmed) {
      if (inList) { parts.push('</ul>'); inList = false; }
      continue;
    }
    const hm = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (hm) {
      if (inList) { parts.push('</ul>'); inList = false; }
      const tag = hm[1].length <= 2 ? 'h3' : 'h4';
      parts.push('<' + tag + '>' + fmtInline(hm[2]) + '</' + tag + '>');
      continue;
    }
    const lm = /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(trimmed);
    if (lm) {
      if (!inList) { parts.push('<ul>'); inList = true; }
      parts.push('<li>' + fmtInline(lm[1]) + '</li>');
      continue;
    }
    if (inList) { parts.push('</ul>'); inList = false; }
    parts.push('<p>' + fmtInline(trimmed) + '</p>');
  }
  if (inList) parts.push('</ul>');
  return '<div class="aid-md">' + parts.join('') + '</div>';
}

export function initShellAiDrawer({ openSettings, toast }) {
  const metaState = {
    prompts: FALLBACK_PROMPTS.slice(),
    holdings: new Set(),
    configured: false,
    model: '',
    loaded: false,
  };

  let root = null;
  let els = null;
  let abortCtrl = null;
  let streaming = false;
  let curReq = null;      // { scope, promptId, code, name, uid, fallbackTitle, fallbackText }
  let curEntities = [];
  let turns = [];         // [{ role: 'user'|'assistant', text, reasoning, err, errCode }]
  let rafId = 0;

  async function refreshMeta() {
    try {
      const res = await fetch('/api/ai/ask/prompts', { headers: { Accept: 'application/json' }, cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      if (!data || data.ok === false) return;
      if (Array.isArray(data.prompts) && data.prompts.length) metaState.prompts = data.prompts;
      metaState.holdings = new Set((data.holding_codes || []).map(code6Of).filter(Boolean));
      metaState.configured = !!data.configured;
      metaState.model = String(data.model || '');
      metaState.loaded = true;
    } catch (_) { /* 静默降级用内置兜底 */ }
  }

  function getMenuMeta() {
    return {
      isHolding(code) {
        const c6 = code6Of(code);
        return !!c6 && metaState.holdings.has(c6);
      },
      getPrompts(scope) {
        const sc = scope || 'stock';
        return metaState.prompts.filter((p) => p && p.scope === sc);
      },
    };
  }

  function stopStream() {
    if (abortCtrl) {
      try { abortCtrl.abort(); } catch (_) {}
      abortCtrl = null;
    }
    streaming = false;
    syncControls();
  }

  function close() {
    stopStream();
    if (root) root.hidden = true;
    document.documentElement.removeAttribute('data-ai-dock');
  }

  function syncControls() {
    if (!els) return;
    els.btnStop.hidden = !streaming;
    els.btnSend.disabled = streaming;
    els.inp.disabled = streaming;
  }

  function renderTurnsNow() {
    rafId = 0;
    if (!els) return;
    const html = turns.map((t) => {
      if (t.role === 'user') {
        return '<div class="aid-msg is-user">' + esc(t.text) + '</div>';
      }
      if (t.err) {
        const uncfg = t.errCode === 'unconfigured';
        return '<div class="aid-msg is-err"><div>' + esc(t.err) + '</div>'
          + '<div class="aid-err-ops">'
          + (uncfg ? '<button type="button" class="aid-btn is-primary" data-aid="settings">⚙ 去配置 API</button>' : '')
          + '<button type="button" class="aid-btn" data-aid="copy-prompt">📋 复制含数据提示词</button>'
          + '</div></div>';
      }
      const thinkHtml = t.reasoning
        ? '<details class="aid-think"><summary>思考过程</summary><div class="aid-think-body">'
          + esc(t.reasoning) + '</div></details>'
        : '';
      const bodyHtml = t.text
        ? renderSafeMarkdown(t.text, curEntities)
        : '<div class="aid-status">正在读取面板数据并等待模型回复…</div>';
      const foot = t.doneMeta
        ? '<div class="aid-status">' + esc(t.doneMeta) + '</div>'
        : '';
      return '<div class="aid-msg is-ai">' + thinkHtml + bodyHtml + foot + '</div>';
    }).join('');
    els.body.innerHTML = html;
    els.body.scrollTop = els.body.scrollHeight;
  }

  function scheduleRender() {
    if (rafId) return;
    rafId = requestAnimationFrame(renderTurnsNow);
  }

  function renderPills() {
    if (!els || !curReq) return;
    const list = metaState.prompts.filter((p) => p.scope === curReq.scope);
    const holding = curReq.scope === 'stock' && getMenuMeta().isHolding(curReq.code);
    const ordered = list.slice().sort((a, b) => {
      if (holding) {
        if (a.requires_holding && !b.requires_holding) return -1;
        if (!a.requires_holding && b.requires_holding) return 1;
      }
      return 0;
    });
    els.pills.innerHTML = ordered.map((p) => {
      const on = p.id === curReq.promptId ? ' is-on' : '';
      return '<button type="button" class="aid-pill' + on + '" data-aid-prompt="' + esc(p.id) + '">'
        + esc(p.title) + '</button>';
    }).join('');
  }

  function buildRequestBody(userQuery) {
    const history = [];
    if (userQuery) {
      for (let i = 0; i < turns.length; i++) {
        const t = turns[i];
        if (t.err || !t.text) continue;
        history.push({ role: t.role, content: t.text });
      }
    }
    return {
      scope: curReq.scope,
      prompt_id: curReq.promptId,
      code: curReq.code || '',
      name: curReq.name || '',
      uid: curReq.uid || '',
      fallback_title: curReq.fallbackTitle || '',
      fallback_text: curReq.fallbackText || '',
      user_query: userQuery || '',
      history: history.slice(-6),
    };
  }

  async function copyFullPrompt() {
    if (!curReq) return;
    try {
      const res = await fetch('/api/ai/ask/prompt', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(buildRequestBody('')),
      });
      const data = await res.json();
      if (!res.ok || !data || data.ok === false) {
        if (typeof toast === 'function') toast('生成提示词失败：' + ((data && data.detail) || res.status));
        return;
      }
      const ok = await copyClip(data.prompt_text || '');
      if (typeof toast === 'function') toast(ok ? '✓ 已复制含面板实时数据的完整提示词' : '复制失败，请检查剪贴板权限');
    } catch (e) {
      if (typeof toast === 'function') toast('复制提示词失败：' + (e && e.message ? e.message : String(e)));
    }
  }

  async function runStream(userQuery) {
    if (!curReq) return;
    stopStream();
    const ctrl = new AbortController();
    abortCtrl = ctrl;
    streaming = true;
    syncControls();

    const body = buildRequestBody(userQuery);
    if (userQuery) turns.push({ role: 'user', text: userQuery });
    const aiTurn = { role: 'assistant', text: '', reasoning: '', err: '', errCode: '', doneMeta: '' };
    turns.push(aiTurn);
    renderTurnsNow();

    try {
      const res = await fetch('/api/ai/ask/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(body),
        signal: ctrl.signal,
      });
      if (!res.ok) {
        let detail = 'HTTP ' + res.status;
        try {
          const j = await res.json();
          if (j && j.detail) detail = j.detail;
        } catch (_) {}
        aiTurn.err = detail;
        renderTurnsNow();
        return;
      }
      if (!res.body || typeof res.body.getReader !== 'function') {
        aiTurn.err = '当前浏览器不支持流式读取';
        renderTurnsNow();
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      let evName = 'message';

      const handleEvent = (ev, dataStr) => {
        let obj = null;
        try { obj = JSON.parse(dataStr); } catch (_) { return; }
        if (ev === 'meta') {
          if (obj.target_label && els) els.title.textContent = obj.target_label;
          if (obj.prompt_title && els) els.sub.textContent = obj.prompt_title + ' · 事实快照 ' + (obj.context_chars || 0) + ' 字';
          if (Array.isArray(obj.entities)) curEntities = obj.entities;
        } else if (ev === 'reasoning') {
          aiTurn.reasoning += String(obj.delta || '');
          scheduleRender();
        } else if (ev === 'delta') {
          aiTurn.text += String(obj.delta || '');
          scheduleRender();
        } else if (ev === 'done') {
          const ms = obj.latency_ms ? (Math.round(obj.latency_ms / 100) / 10 + 's') : '';
          aiTurn.doneMeta = [obj.model || '', ms].filter(Boolean).join(' · ');
          renderTurnsNow();
        } else if (ev === 'error') {
          aiTurn.errCode = String(obj.code || 'upstream');
          aiTurn.err = String(obj.detail || '调用失败');
          renderTurnsNow();
        }
      };

      while (true) {
        const step = await reader.read();
        if (step.done) break;
        buf += decoder.decode(step.value, { stream: true });
        let idx = buf.indexOf('\n');
        while (idx >= 0) {
          const line = buf.slice(0, idx).replace(/\r$/, '');
          buf = buf.slice(idx + 1);
          if (!line) {
            evName = 'message';
          } else if (line.startsWith('event:')) {
            evName = line.slice(6).trim();
          } else if (line.startsWith('data:')) {
            handleEvent(evName, line.slice(5).trim());
          }
          idx = buf.indexOf('\n');
        }
      }
    } catch (e) {
      if (!(e && e.name === 'AbortError')) {
        aiTurn.err = '连接中断：' + (e && e.message ? e.message : String(e));
        renderTurnsNow();
      }
    } finally {
      if (abortCtrl === ctrl) abortCtrl = null;
      streaming = false;
      syncControls();
    }
  }

  function ensureDrawer() {
    if (root && root.isConnected) return root;
    const node = document.createElement('aside');
    node.id = 'ai-ask-drawer';
    node.className = 'ai-ask-drawer';
    node.setAttribute('data-un', '1');
    node.setAttribute('aria-label', 'AI 随手问');
    node.hidden = true;
    node.innerHTML =
      '<div class="aid-hd">'
      + '<div class="aid-hd-l"><div class="aid-title" data-aid-el="title">✨ AI 随手问</div>'
      + '<div class="aid-sub" data-aid-el="sub">点击右键或 K 线 AI 按钮即可发起分析</div></div>'
      + '<div class="aid-hd-ops">'
      + '<button type="button" class="aid-btn" data-aid="copy-prompt" title="复制含实时数据的完整提示词">📋 提示词</button>'
      + '<button type="button" class="aid-btn is-danger" data-aid="stop" hidden>⏹ 停止</button>'
      + '<button type="button" class="aid-btn" data-aid="close" aria-label="关闭">✕</button>'
      + '</div></div>'
      + '<div class="aid-pills" data-aid-el="pills"></div>'
      + '<div class="aid-body" data-aid-el="body"></div>'
      + '<form class="aid-ft" data-aid-el="form">'
      + '<input type="text" class="aid-inp" data-aid-el="inp" placeholder="继续追问（Enter 发送 · Esc 收起）" autocomplete="off" />'
      + '<button type="submit" class="aid-btn is-primary" data-aid-el="send">发送</button>'
      + '</form>';
    document.body.append(node);

    els = {
      title: node.querySelector('[data-aid-el="title"]'),
      sub: node.querySelector('[data-aid-el="sub"]'),
      pills: node.querySelector('[data-aid-el="pills"]'),
      body: node.querySelector('[data-aid-el="body"]'),
      form: node.querySelector('[data-aid-el="form"]'),
      inp: node.querySelector('[data-aid-el="inp"]'),
      btnSend: node.querySelector('[data-aid-el="send"]'),
      btnStop: node.querySelector('[data-aid="stop"]'),
    };

    node.addEventListener('click', (ev) => {
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-aid], [data-aid-prompt]') : null;
      if (!btn) return;
      const pid = btn.getAttribute('data-aid-prompt');
      if (pid && curReq) {
        curReq = Object.assign({}, curReq, { promptId: pid });
        turns = [];
        renderPills();
        runStream('');
        return;
      }
      const act = btn.getAttribute('data-aid');
      if (act === 'close') close();
      else if (act === 'stop') stopStream();
      else if (act === 'copy-prompt') copyFullPrompt();
      else if (act === 'settings') {
        if (typeof openSettings === 'function') openSettings();
      }
    });

    els.form.addEventListener('submit', (ev) => {
      ev.preventDefault();
      const q = String(els.inp.value || '').trim();
      if (!q || streaming || !curReq) return;
      els.inp.value = '';
      runStream(q);
    });

    node.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') {
        ev.stopPropagation();
        if (streaming) stopStream();
        else close();
      }
    });

    root = node;
    return node;
  }

  function ask(detail) {
    const d = detail && typeof detail === 'object' ? detail : {};
    const scope = (d.scope === 'news' || d.scope === 'sector') ? d.scope : 'stock';
    const defPrompt = (metaState.prompts.find((p) => p.scope === scope && p.default) || FALLBACK_PROMPTS[0]).id;
    curReq = {
      scope,
      promptId: String(d.promptId || defPrompt),
      code: String(d.code || ''),
      name: String(d.name || ''),
      uid: String(d.uid || d.newsUid || ''),
      fallbackTitle: String(d.fallbackTitle || d.name || ''),
      fallbackText: String(d.fallbackText || ''),
    };
    curEntities = [];
    turns = [];
    ensureDrawer();
    root.hidden = false;
    document.documentElement.setAttribute('data-ai-dock', 'open');
    els.title.textContent = curReq.name || curReq.code || '✨ AI 随手问';
    els.sub.textContent = '正在组装面板事实快照…';
    renderPills();
    runStream(String(d.userQuery || ''));
  }

  const onAskEv = (ev) => { ask(ev && ev.detail); };
  const onRefreshHoldings = () => { refreshMeta(); };
  document.addEventListener('panel:ai-ask', onAskEv);
  document.addEventListener('panel:watchlist-updated', onRefreshHoldings);
  document.addEventListener('panel:real-ledger-updated', onRefreshHoldings);
  document.addEventListener('panel:ai-config-updated', onRefreshHoldings);

  setTimeout(() => { refreshMeta(); }, 300);

  return {
    ask,
    close,
    getMenuMeta,
    refreshMeta,
    destroy() {
      close();
      if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
      document.removeEventListener('panel:ai-ask', onAskEv);
      document.removeEventListener('panel:watchlist-updated', onRefreshHoldings);
      document.removeEventListener('panel:real-ledger-updated', onRefreshHoldings);
      document.removeEventListener('panel:ai-config-updated', onRefreshHoldings);
      if (root && root.parentNode) root.remove();
      root = null;
      els = null;
    },
  };
}
