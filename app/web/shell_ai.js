// 面板 v2 壳 · 侧边栏通用 AI API 设置 + 全局「AI 复盘与契约提示词工坊」弹窗（纯 ESM，零裸色）
import { esc } from './shared/format.js';
import { initShellAiSettings } from './shell_ai_settings.js';

const TIMEOUT_FAST_MS = 12000;
const TIMEOUT_TEST_MS = 50000;
const TIMEOUT_GEN_MS = 255000;

async function copyText(text) {
  const s = String(text || '');
  if (!s) return false;
  try {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(s);
      return true;
    }
  } catch (_) { /* 降级 textarea 复制 */ }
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

async function reqJson(method, url, body, { timeoutMs = TIMEOUT_FAST_MS, signal } = {}) {
  const ctrl = new AbortController();
  let timedOut = false;
  let extAborted = false;
  const onExtAbort = () => { extAborted = true; ctrl.abort(); };
  if (signal) {
    if (signal.aborted) {
      const e = new Error('请求已取消');
      e.aborted = true;
      throw e;
    }
    signal.addEventListener('abort', onExtAbort, { once: true });
  }
  const timer = timeoutMs > 0 ? setTimeout(() => { timedOut = true; ctrl.abort(); }, timeoutMs) : null;
  const opts = method === 'POST'
    ? {
      method: 'POST',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {}),
      signal: ctrl.signal,
    }
    : { headers: { Accept: 'application/json' }, signal: ctrl.signal };
  try {
    const res = await fetch(url, opts);
    const txt = await res.text();
    let data = null;
    let isJson = false;
    try {
      data = txt ? JSON.parse(txt) : null;
      isJson = data !== null && typeof data === 'object';
    } catch (_) {
      data = null;
      isJson = false;
    }
    const looksHtml = /^\s*<!doctype\s+html|^\s*<html/i.test(txt || '');
    if (!isJson) {
      const err = new Error(looksHtml ? '作战面板内核正在唤醒或重启，返回了非 JSON 页面，请稍候重试' : (txt || ('HTTP ' + res.status)));
      err.status = res.status;
      err.waking = looksHtml || res.status === 503;
      err.nonJson = true;
      throw err;
    }
    if (!res.ok || data.ok === false) {
      const err = new Error((data && data.detail) || (data && data.error) || ('HTTP ' + res.status));
      err.status = res.status;
      err.payload = data;
      err.waking = !!(res.status === 503 || (data && data.waking));
      throw err;
    }
    return data;
  } catch (e) {
    if (extAborted) {
      const err = new Error('请求已取消');
      err.aborted = true;
      throw err;
    }
    if (timedOut || (e && e.name === 'AbortError')) {
      const err = new Error('请求超时（>' + Math.round(timeoutMs / 1000) + 's），后端可能繁忙或尚未就绪');
      err.timeout = true;
      throw err;
    }
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', onExtAbort);
  }
}

export function initShellAi({ openSettings, closeSettings, selectCard, findCardByPlugin, doRestart, toast }) {
  let cfg = { configured: false, provider: 'deepseek', base_url: '', model: '', reasoning_effort: 'auto', has_key: false, key_masked: '', presets: [] };
  let bundle = null;
  let modal = null;
  let activeTab = 'api';          // api | prompt | skill
  let promptMode = 'agent';       // agent | standalone
  let loadState = 'idle';         // idle | loading | ready | error
  let loadError = null;
  let openSeq = 0;
  let loadAbortCtrl = null;
  let lastDetail = null;
  let extraNote = '';
  let confirmOverwrite = false;
  let busyGen = false;
  let genMsg = '';
  let genMsgKind = '';            // '' | ok | err

  const settingsCtl = initShellAiSettings({
    reqJson,
    copyText,
    toast,
    onConfigChange: (nextCfg) => {
      cfg = nextCfg || cfg;
      if (modal && !modal.hidden) paintModal();
    },
  });
  const loadConfig = (opts) => settingsCtl.loadConfig(opts);

  const jumpToApiSettings = () => {
    closeModal();
    if (typeof openSettings === 'function') openSettings();
    settingsCtl.focusApiKey();
  };

  const resolveExistingKind = (b) => {
    if (!b) return 'none';
    if (b.existing_kind) return String(b.existing_kind);
    if (!b.exists) return 'none';
    return b.existing_is_starter ? 'starter' : 'formal';
  };

  const renderErrorState = (err) => {
    const status = err && err.status;
    let title = '读取今日复盘数据包失败';
    let desc = (err && err.message) ? err.message : String(err || '未知错误');
    if (status === 404) {
      title = '后端进程较旧，缺少 /api/ai/* 接口（HTTP 404）';
      desc = '当前运行的面板服务尚未加载最新 AI 复盘接口。请点击下方「⚡ 一键重启面板」，就绪后即可正常使用。';
    } else if (status === 503 || (err && err.waking)) {
      title = '作战面板内核正在唤醒或重启中（HTTP 503）';
      desc = '请等待 2–5 秒后点击「↻ 重试」；若长时间未恢复，可点击「⚡ 一键重启面板」。';
    } else if (err && err.timeout) {
      title = '请求超时，后端响应过慢';
      desc = (err.message || '读取盘后数据包超过 12 秒未返回') + '。请重试，若仍卡住请一键重启面板。';
    }
    const restartBtn = typeof doRestart === 'function'
      ? '<button type="button" class="btn" data-air="restart">⚡ 一键重启面板</button>'
      : '';
    return '<div class="air-pane">'
      + '<div class="air-warn"><b>' + esc(title) + '</b><div class="air-err-desc">' + esc(desc) + '</div></div>'
      + '<div class="air-ops">'
      + '<button type="button" class="btn primary" data-air="retry">↻ 重试</button>'
      + restartBtn
      + '<button type="button" class="btn" data-air="open-settings">⚙ 侧边栏设置</button>'
      + '</div></div>';
  };

  // ---------------------------------------------------------------- 全局「AI 复盘与契约提示词工坊」弹窗
  const ensureModal = () => {
    if (modal) return modal;
    const el = document.createElement('div');
    el.id = 'ai-review-modal';
    el.className = 'air-mask';
    el.hidden = true;
    el.innerHTML =
      '<div class="air-dlg" role="dialog" aria-modal="true" aria-label="AI 每日复盘与契约提示词工坊">'
      + '<div class="air-hd">'
      + '<div class="air-hd-l"><span class="air-title">✨ AI 每日复盘与契约提示词工坊</span>'
      + '<span class="air-sub" id="air-sub">正在读取今日盘后数据与持仓/选股池…</span></div>'
      + '<button type="button" class="air-x" data-air="close" aria-label="关闭">✕</button>'
      + '</div>'
      + '<div class="air-meta" id="air-meta"></div>'
      + '<div class="air-tabs" role="tablist">'
      + '<button type="button" class="air-tab" data-airtab="api" role="tab">⚡ API 一键生成复盘</button>'
      + '<button type="button" class="air-tab" data-airtab="prompt" role="tab">📋 复制提示词（Workbuddy / Agent）</button>'
      + '<button type="button" class="air-tab" data-airtab="skill" role="tab">🧩 契约 Skill（battle-panel）</button>'
      + '</div>'
      + '<div class="air-bd" id="air-bd"></div>'
      + '</div>';
    document.body.append(el);
    el.addEventListener('input', (ev) => {
      const t = ev.target;
      if (t && t.id === 'air-extra') extraNote = t.value;
    });
    el.addEventListener('change', (ev) => {
      const t = ev.target;
      if (t && t.id === 'air-overwrite') {
        confirmOverwrite = !!t.checked;
        const btn = el.querySelector('[data-air="generate"]');
        if (btn && resolveExistingKind(bundle) === 'formal') {
          btn.disabled = busyGen || !cfg.configured || !confirmOverwrite;
        }
      }
    });
    el.addEventListener('click', async (ev) => {
      if (ev.target === el) { closeModal(); return; }
      const btn = ev.target && ev.target.closest ? ev.target.closest('[data-air], [data-airtab], [data-pmode]') : null;
      if (!btn) return;
      if (btn.hasAttribute('data-airtab')) {
        activeTab = btn.getAttribute('data-airtab') || 'api';
        paintModal();
        return;
      }
      if (btn.hasAttribute('data-pmode')) {
        promptMode = btn.getAttribute('data-pmode') || 'agent';
        paintModal();
        return;
      }
      const act = btn.getAttribute('data-air');
      if (act === 'close') { closeModal(); return; }
      if (act === 'open-settings') { jumpToApiSettings(); return; }
      if (act === 'retry') { openModal(lastDetail); return; }
      if (act === 'restart') {
        closeModal();
        if (typeof doRestart === 'function') doRestart();
        return;
      }
      if (act === 'copy-prompt') {
        const txt = promptMode === 'standalone' ? (bundle && bundle.standalone_prompt) : (bundle && bundle.agent_prompt);
        const ok = await copyText(txt);
        if (typeof toast === 'function') toast(ok ? '✓ 已复制提示词，可直接粘贴给 Workbuddy / 其他 Agent' : '✗ 复制失败，请手动全选复制');
        return;
      }
      if (act === 'copy-skill-install') {
        const ok = await copyText(bundle && bundle.skill_install_prompt);
        if (typeof toast === 'function') toast(ok ? '✓ 已复制 AI 自动安装 Skill 提示词' : '✗ 复制失败');
        return;
      }
      if (act === 'copy-skill-contract') {
        const ok = await copyText(bundle && bundle.skill_contract_md);
        if (typeof toast === 'function') toast(ok ? '✓ 已复制 battle-panel 复盘契约全文' : '✗ 复制失败');
        return;
      }
      if (act === 'generate') {
        await runGenerate();
        return;
      }
      if (act === 'open-review') {
        closeModal();
        const card = typeof findCardByPlugin === 'function' ? findCardByPlugin('review') : null;
        if (card && typeof selectCard === 'function') selectCard(card.key);
        return;
      }
    });
    modal = el;
    return modal;
  };

  const paintModal = () => {
    if (!modal) return;
    const sub = modal.querySelector('#air-sub');
    const meta = modal.querySelector('#air-meta');
    const bd = modal.querySelector('#air-bd');
    for (const t of modal.querySelectorAll('.air-tab')) {
      const on = t.getAttribute('data-airtab') === activeTab;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    }
    if (loadState === 'error') {
      if (sub) sub.textContent = '加载失败，请重试或重启面板';
      if (meta) meta.innerHTML = '';
      if (bd) bd.innerHTML = renderErrorState(loadError);
      return;
    }
    if (loadState !== 'ready' || !bundle) {
      if (sub) sub.textContent = '正在读取今日盘后数据与持仓/选股池…';
      if (meta) meta.innerHTML = '';
      if (bd) bd.innerHTML = '<div class="air-empty">正在加载今日盘后事实包与预制提示词…</div>';
      return;
    }
    const ps = bundle.pools_summary || {};
    const hNames = (ps.holdings || []).map((x) => x.name + '(' + x.code6 + ')');
    const pNames = (ps.today_pool || []).map((x) => x.name + '(' + x.code6 + ')');
    const kind = resolveExistingKind(bundle);
    if (sub) {
      sub.textContent = '目标交易日 ' + bundle.date + '（' + (bundle.weekday || '') + '）· 仅检持仓池 + 当日选股池，杜绝大段文字墙';
    }
    if (meta) {
      meta.innerHTML =
        '<div class="air-chip"><b>持仓池</b> ' + (ps.holdings_count || 0) + ' 只'
        + (hNames.length ? ('：' + esc(hNames.slice(0, 4).join('、'))) : '（空仓）') + '</div>'
        + '<div class="air-chip"><b>当日选股池(' + esc(ps.mmdd || '') + ')</b> ' + (ps.today_pool_count || 0) + ' 只'
        + (pNames.length ? ('：' + esc(pNames.slice(0, 4).join('、'))) : '（空）') + '</div>'
        + '<div class="air-chip air-chip-api' + (cfg.configured ? ' is-ok' : '') + '">'
        + (cfg.configured ? ('⚡ API 就绪：' + esc(cfg.model || cfg.provider)) : '⚠ 尚未配置 API')
        + ' <button type="button" class="air-link" data-air="open-settings">⚙ 侧边栏设置</button></div>';
    }
    if (!bd) return;
    if (activeTab === 'api') {
      let statusBlock = '';
      let opsBlock = '';
      if (kind === 'formal') {
        statusBlock =
          '<div class="air-ok-bar">✓ 今日正式复盘已生成（<code>日复盘 ' + esc(bundle.date) + '.md</code>），为防误触覆盖默认锁定重生成。</div>';
        opsBlock =
          '<div class="air-ops">'
          + '<button type="button" class="btn primary" data-air="open-review">📖 直接查看今日复盘</button>'
          + '</div>'
          + '<div class="air-regen-box">'
          + '<label class="air-chk"><input type="checkbox" id="air-overwrite"' + (confirmOverwrite ? ' checked' : '') + ' /> 确认覆盖今日已有正式复盘（<code>日复盘 ' + esc(bundle.date) + '.md</code>）</label>'
          + '<div class="air-ops">'
          + '<button type="button" class="btn danger" data-air="generate"' + (busyGen || !cfg.configured || !confirmOverwrite ? ' disabled' : '') + '>'
          + (busyGen ? '⏳ 正在重新生成并覆盖…' : '↻ 重新生成并覆盖') + '</button>'
          + '</div></div>';
      } else if (kind === 'starter' || kind === 'demo') {
        statusBlock =
          '<div class="air-hint">当前 <code>日复盘 ' + esc(bundle.date) + '.md</code> 为' + (kind === 'demo' ? ' DEMO 演示样例' : '首日自动引导占位稿') + '，可直接一键替换为今日正式复盘。</div>';
        opsBlock =
          '<div class="air-ops">'
          + '<button type="button" class="btn primary" data-air="generate"' + (busyGen || !cfg.configured ? ' disabled' : '') + '>'
          + (busyGen ? '⏳ 正在调用模型生成复盘…' : '✨ 一键生成今日正式复盘') + '</button>'
          + '<button type="button" class="btn" data-air="open-review">📖 打开复盘页</button>'
          + '</div>';
      } else {
        statusBlock =
          '<div class="air-hint">今日尚未生成复盘，生成后自动写入 <code>夏天-activity/每日复盘/日复盘 ' + esc(bundle.date) + '.md</code> 并即时点亮复盘页。</div>';
        opsBlock =
          '<div class="air-ops">'
          + '<button type="button" class="btn primary" data-air="generate"' + (busyGen || !cfg.configured ? ' disabled' : '') + '>'
          + (busyGen ? '⏳ 正在调用模型生成复盘…' : '✨ 立即生成今日复盘并写入面板') + '</button>'
          + '<button type="button" class="btn" data-air="open-review">📖 打开复盘页</button>'
          + '</div>';
      }
      const msgCls = 'msg' + (genMsgKind === 'err' ? ' err' : (genMsgKind === 'ok' ? ' ok' : ''));
      bd.innerHTML =
        '<div class="air-pane">'
        + (cfg.configured ? '' : '<div class="air-warn">请先点击右上「⚙ 侧边栏设置」填入 DeepSeek / OpenAI / 本地 Ollama 等兼容 API，或切到右侧标签直接复制提示词给 Workbuddy 等 Agent 生成。</div>')
        + statusBlock
        + '<label class="air-lbl" for="air-extra">补充关注点（可选）：</label>'
        + '<input type="text" id="air-extra" class="air-inp" value="' + esc(extraNote) + '" placeholder="例如：重点点评我今日选股池标的的量价承接，或明日防御底线…" />'
        + opsBlock
        + '<div class="' + msgCls + '" id="air-gen-msg">' + esc(genMsg) + '</div>'
        + '<details class="air-fold"><summary>预览本次自动注入的盘后事实数据包（' + (bundle.data_digest || '').length + ' 字）</summary>'
        + '<pre class="air-pre">' + esc(bundle.data_digest || '') + '</pre></details>'
        + '</div>';
    } else if (activeTab === 'prompt') {
      const txt = promptMode === 'standalone' ? (bundle.standalone_prompt || '') : (bundle.agent_prompt || '');
      const formalTip = kind === 'formal'
        ? '<div class="air-warn">提示：今日正式复盘（<code>日复盘 ' + esc(bundle.date) + '.md</code>）已存在，提示词已自动附加防覆盖提醒。</div>'
        : '';
      bd.innerHTML =
        '<div class="air-pane">'
        + formalTip
        + '<div class="air-subbar">'
        + '<div class="air-seg">'
        + '<button type="button" class="air-seg-b' + (promptMode === 'agent' ? ' active' : '') + '" data-pmode="agent">🤖 本地 Agent（Workbuddy / Cursor / Claude）</button>'
        + '<button type="button" class="air-seg-b' + (promptMode === 'standalone' ? ' active' : '') + '" data-pmode="standalone">🌐 含今日数据包（网页版 AI 通用）</button>'
        + '</div>'
        + '<button type="button" class="btn primary" data-air="copy-prompt">📋 一键复制提示词</button>'
        + '</div>'
        + '<div class="air-hint">' + (promptMode === 'agent'
          ? '适合 Workbuddy / Cursor / Claude Code / Antigravity 等可读写本地文件的 Agent：已自动填入你的真实本地路径、今日持仓池与选股池名单。'
          : '适合没有本地文件权限的网页聊天窗口：已内嵌今日全部盘后真实数据与报纸卡片契约，生成后另存为 <code>日复盘 ' + esc(bundle.date) + '.md</code> 即可。') + '</div>'
        + '<pre class="air-pre">' + esc(txt) + '</pre>'
        + '</div>';
    } else {
      const demoTip = bundle.is_demo
        ? '<div class="air-warn">当前处于 DEMO 演示模式：请先在桌面启动器切回真实模式（REAL）后再将 Skill 绑定到外部 Agent，避免误绑演示目录。</div>'
        : '';
      bd.innerHTML =
        '<div class="air-pane">'
        + demoTip
        + '<div class="air-hint">无 API 用户只需把 <code>battle-panel</code> 渐进式 Skill 交给 Workbuddy / Claude Code / Cursor / Antigravity 安装一次，以后每天说一句「写今天复盘」即可自动按报纸级卡片契约落盘。</div>'
        + '<div class="air-ops">'
        + '<button type="button" class="btn primary" data-air="copy-skill-install">🤖 复制 AI 自动安装 Skill 提示词</button>'
        + '<button type="button" class="btn" data-air="copy-skill-contract">📄 复制每日复盘契约全文</button>'
        + '</div>'
        + '<pre class="air-pre">' + esc(bundle.skill_install_prompt || '') + '\n\n==============================\n\n' + esc(bundle.skill_contract_md || '') + '</pre>'
        + '</div>';
    }
  };

  const runGenerate = async () => {
    if (busyGen || !bundle) return;
    const kind = resolveExistingKind(bundle);
    let overwrite = false;
    if (kind === 'formal') {
      if (!confirmOverwrite) return;
      if (typeof window !== 'undefined' && typeof window.confirm === 'function') {
        const ok = window.confirm('今日正式复盘（日复盘 ' + bundle.date + '.md）已存在，确认要重新生成并覆盖吗？');
        if (!ok) return;
      }
      overwrite = true;
    } else if (kind === 'starter' || kind === 'demo') {
      overwrite = true;
    }
    const extraEl = modal && modal.querySelector('#air-extra');
    if (extraEl) extraNote = extraEl.value;
    busyGen = true;
    genMsg = '⏳ 正在调用 ' + (cfg.model || 'AI') + ' 生成结构化报纸复盘（约 15–60 秒，推理/本地模型可能更久）…';
    genMsgKind = '';
    paintModal();
    try {
      const res = await reqJson('POST', '/api/ai/review/generate', {
        date: bundle.date,
        extra_note: String(extraNote || '').trim(),
        overwrite,
      }, { timeoutMs: TIMEOUT_GEN_MS });
      bundle.exists = true;
      bundle.existing_is_starter = false;
      bundle.existing_kind = 'formal';
      confirmOverwrite = false;
      busyGen = false;
      genMsg = '✓ 已生成 ' + res.file + '（' + res.model + ' · ' + res.elapsed_s + 's），点击「直接查看今日复盘」即可阅读！';
      genMsgKind = 'ok';
      paintModal();
      if (typeof toast === 'function') toast('✓ 已生成 ' + res.file);
      try { document.dispatchEvent(new CustomEvent('panel:review-generated', { detail: res })); } catch (_) {}
    } catch (e) {
      busyGen = false;
      genMsg = '✗ 生成失败：' + (e && e.message ? e.message : String(e));
      genMsgKind = 'err';
      paintModal();
    }
  };

  const openModal = async (detail) => {
    ensureModal();
    if (typeof closeSettings === 'function') closeSettings();
    if (busyGen && bundle) {
      modal.hidden = false;
      if (detail && detail.tab) activeTab = detail.tab;
      paintModal();
      return;
    }
    if (loadAbortCtrl) {
      try { loadAbortCtrl.abort(); } catch (_) {}
    }
    loadAbortCtrl = new AbortController();
    const signal = loadAbortCtrl.signal;
    const seq = ++openSeq;
    lastDetail = detail || null;
    bundle = null;
    loadState = 'loading';
    loadError = null;
    confirmOverwrite = false;
    genMsg = '';
    genMsgKind = '';
    modal.hidden = false;
    activeTab = (detail && detail.tab) ? detail.tab : (cfg.configured ? 'api' : 'prompt');
    paintModal();

    const d = (detail && detail.date) ? ('?date=' + encodeURIComponent(detail.date)) : '';
    const [, promptRes] = await Promise.allSettled([
      loadConfig({ signal }),
      reqJson('GET', '/api/ai/review/prompt' + d, null, { timeoutMs: TIMEOUT_FAST_MS, signal }),
    ]);
    if (seq !== openSeq || signal.aborted) return;
    if (promptRes.status === 'fulfilled') {
      bundle = promptRes.value;
      loadState = 'ready';
      loadError = null;
      if (cfg.configured && activeTab === 'prompt' && !(detail && detail.tab)) activeTab = 'api';
    } else {
      bundle = null;
      loadState = 'error';
      loadError = promptRes.reason || new Error('读取失败');
    }
    paintModal();
  };

  const closeModal = () => {
    if (loadAbortCtrl) {
      try { loadAbortCtrl.abort(); } catch (_) {}
      loadAbortCtrl = null;
    }
    if (modal) modal.hidden = true;
  };

  const onOpenEvent = (ev) => { openModal(ev && ev.detail); };
  const onSettingsEvent = () => { jumpToApiSettings(); };
  const onKeydown = (ev) => { if (ev.key === 'Escape' && modal && !modal.hidden) closeModal(); };
  document.addEventListener('panel:open-ai-review', onOpenEvent);
  document.addEventListener('panel:open-ai-settings', onSettingsEvent);
  document.addEventListener('keydown', onKeydown);

  loadConfig();
  return {
    loadConfig,
    openModal,
    closeModal,
    openSettings: jumpToApiSettings,
    destroy() {
      closeModal();
      document.removeEventListener('panel:open-ai-review', onOpenEvent);
      document.removeEventListener('panel:open-ai-settings', onSettingsEvent);
      document.removeEventListener('keydown', onKeydown);
      if (modal && modal.parentNode) modal.remove();
      modal = null;
    },
  };
}
