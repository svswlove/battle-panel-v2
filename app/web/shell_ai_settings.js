// 侧边栏 AI 模型配置 · 小白 3 步引导（填接口与 Key → 一键检测选模型 → 选思考强度）+ MCP 接入条
import { esc } from './shared/format.js';

const TIMEOUT_FAST_MS = 12000, TIMEOUT_DETECT_MS = 25000, TIMEOUT_TEST_MS = 50000, MANUAL_VAL = '__manual__';
const EFFORT_LABELS = { auto: '默认', off: '关闭', low: '轻度', medium: '标准', high: '深度' };
const EFFORT_TOKS = ['o1', 'o3', 'o4', 'gpt-5', 'gemini-2.5', 'gemini-3', 'gemini-4', 'claude-3-7', 'claude-3.7', 'claude-sonnet-4', 'claude-opus-4', 'grok-3-mini', 'grok-4'];
const TOGGLE_TOKS = ['qwen3', 'qwen-plus', 'qwen-max', 'qwen-turbo', 'glm-4.5', 'glm-4.6', 'glm-4.7', 'glm-z1', 'doubao-seed', 'doubao-1-5-thinking', 'doubao-1.5-thinking', 'kimi-k2-thinking', 'deepseek-v3.1', 'deepseek-v3.2', 'hunyuan-t1'];
const FIXED_TOKS = ['deepseek-reasoner', 'deepseek-r1', '-r1', '/r1', 'qwq', 'marco-o1', 'thinking'];

function guessLocalCaps(id) {
  const ml = String(id || '').trim().toLowerCase();
  if (EFFORT_TOKS.some((t) => ml.includes(t))) {
    const noOff = ['gemini-2.5-pro', 'o1', 'o3', 'o4'].some((t) => ml.includes(t));
    return { id, thinking_mode: 'effort', vision: false, thinking_label: '🧠 可调思考', thinking_levels: noOff ? ['auto', 'low', 'medium', 'high'] : ['auto', 'off', 'low', 'medium', 'high'], thinking_hint: noOff ? '支持轻/中/深调节思考强度（不可完全关闭）。' : '支持自由调节思考强度（盘中速问建议关闭/轻度，复盘选标准/深度）。' };
  }
  if (TOGGLE_TOKS.some((t) => ml.includes(t))) return { id, thinking_mode: 'toggle', thinking_levels: ['auto', 'off', 'low', 'medium', 'high'], thinking_label: '🧠 可开关思考', thinking_hint: '支持开启或关闭深度思考（盘中速问建议关闭，复杂分析可开标准/深度）。', vision: false };
  if (FIXED_TOKS.some((t) => ml.includes(t))) return { id, thinking_mode: 'fixed', thinking_levels: ['auto'], thinking_label: '🧠 固定深度思考', thinking_hint: '该模型内置固定深度思考，开箱即推理，无需手动调档。', vision: false };
  return { id, thinking_mode: 'none', thinking_levels: ['auto'], thinking_label: '⚡ 标准快答', thinking_hint: '常规快速对话模型，响应快、无独立思考强度档位。', vision: false };
}

const optionLabel = (m) => { const tags = [m.thinking_label, m.vision ? '👁识图' : ''].filter(Boolean); return tags.length ? `${m.id} · ${tags.join(' ')}` : m.id; };

export function initShellAiSettings({ reqJson, copyText, toast, onConfigChange }) {
  const byId = (id) => (typeof document !== 'undefined' ? document.getElementById(id) : null);
  const ui = {
    sec: byId('sec-ai-settings'), fold: byId('ai-settings-fold'), pill: byId('ai-status-pill'),
    provider: byId('ai-provider'), baseUrl: byId('ai-base-url'), apiKey: byId('ai-api-key'),
    btnDetect: byId('btn-ai-detect'), modelFilter: byId('ai-model-filter'), modelSelect: byId('ai-model-select'),
    model: byId('ai-model'), thinkBadge: byId('ai-think-badge'), effortSeg: byId('ai-effort-seg'),
    thinkHint: byId('ai-think-hint'), btnSave: byId('btn-ai-save'), btnTest: byId('btn-ai-test'),
    btnClear: byId('btn-ai-clear'), msg: byId('ai-msg'), mcpUrl: byId('ai-mcp-url'),
    btnMcpUrl: byId('btn-mcp-copy-url'), btnMcpCfg: byId('btn-mcp-copy-cfg'),
  };

  let cfg = { configured: false, provider: 'deepseek', base_url: '', model: '', reasoning_effort: 'auto', model_capabilities: null, has_key: false, key_masked: '', presets: [] };
  let detectedModels = [], manualMode = true, curEffort = 'auto';

  const setMsg = (text, kind) => { if (ui.msg) { ui.msg.textContent = text || ''; ui.msg.className = 'msg' + (kind === 'err' ? ' err' : (kind === 'ok' ? ' ok' : '')); } };
  const currentModelId = () => (ui.model ? ui.model.value.trim() : (cfg.model || ''));
  const findCaps = (modelId) => { const id = String(modelId || '').trim(); return detectedModels.find((m) => m?.id === id) || (cfg.model_capabilities?.id === id ? cfg.model_capabilities : guessLocalCaps(id)); };

  const paintEffortUi = (modelId) => {
    const caps = findCaps(modelId);
    const levels = Array.isArray(caps.thinking_levels) && caps.thinking_levels.length ? caps.thinking_levels : ['auto'];
    if (!levels.includes(curEffort)) curEffort = 'auto';
    if (ui.thinkBadge) { ui.thinkBadge.textContent = caps.thinking_label || '⚡ 标准快答'; ui.thinkBadge.className = 'ai-think-badge' + (caps.thinking_mode !== 'none' ? ' is-think' : ''); }
    ui.effortSeg?.querySelectorAll('button[data-effort]').forEach((btn) => {
      const eff = btn.getAttribute('data-effort') || 'auto';
      btn.disabled = !levels.includes(eff); btn.classList.toggle('is-on', eff === curEffort); btn.setAttribute('aria-pressed', eff === curEffort ? 'true' : 'false');
    });
    if (ui.thinkHint) ui.thinkHint.textContent = caps.thinking_hint || '';
  };

  const paintModelSelect = (keepSelected) => {
    if (!ui.modelSelect) return;
    if (!detectedModels.length) {
      ui.modelSelect.hidden = true; if (ui.modelFilter) ui.modelFilter.hidden = true; if (ui.model) ui.model.hidden = false; manualMode = true; return;
    }
    if (ui.modelFilter) ui.modelFilter.hidden = detectedModels.length <= 8;
    const kw = ui.modelFilter ? ui.modelFilter.value.trim().toLowerCase() : '';
    const filtered = kw ? detectedModels.filter((m) => m.id.toLowerCase().includes(kw)) : detectedModels;
    const cur = keepSelected != null ? String(keepSelected) : currentModelId();
    const opts = filtered.map((m) => `<option value="${esc(m.id)}">${esc(optionLabel(m))}</option>`);
    if (cur && !filtered.some((m) => m.id === cur) && !manualMode) opts.unshift(`<option value="${esc(cur)}">${esc(cur)}（当前）</option>`);
    opts.push(`<option value="${MANUAL_VAL}">✏️ 手动输入模型名…</option>`);
    ui.modelSelect.innerHTML = opts.join(''); ui.modelSelect.hidden = false;
    if (manualMode) { ui.modelSelect.value = MANUAL_VAL; if (ui.model) ui.model.hidden = false; }
    else {
      const target = cur && (filtered.some((m) => m.id === cur) || detectedModels.some((m) => m.id === cur)) ? cur : (filtered[0]?.id || MANUAL_VAL);
      ui.modelSelect.value = target;
      if (target === MANUAL_VAL) { manualMode = true; if (ui.model) ui.model.hidden = false; }
      else if (ui.model) { ui.model.value = target; ui.model.hidden = true; }
    }
    paintEffortUi(currentModelId());
  };

  const paintDrawerCfg = () => {
    if (ui.pill) {
      const effTag = cfg.reasoning_effort && cfg.reasoning_effort !== 'auto' ? (' · ' + (EFFORT_LABELS[cfg.reasoning_effort] || cfg.reasoning_effort)) : '';
      ui.pill.textContent = cfg.configured ? `已就绪 · ${cfg.model || cfg.provider}${effTag}` : '未配置';
      ui.pill.className = 'ai-pill' + (cfg.configured ? ' is-ok' : '');
    }
    if (ui.provider && Array.isArray(cfg.presets) && cfg.presets.length) {
      if (!ui.provider.options.length) ui.provider.innerHTML = cfg.presets.map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
      ui.provider.value = cfg.provider || 'deepseek';
    }
    if (ui.baseUrl) ui.baseUrl.value = cfg.base_url || '';
    if (ui.model) ui.model.value = cfg.model || '';
    curEffort = cfg.reasoning_effort || 'auto';
    if (ui.apiKey) {
      ui.apiKey.value = '';
      ui.apiKey.placeholder = cfg.has_key ? `已加密保存 ${cfg.key_masked || '••••'}（留空保持不变）` : (cfg.key_optional ? '本地接口可留空' : '粘贴 API Key（本机 DPAPI 加密）');
    }
    paintModelSelect(cfg.model || ''); paintEffortUi(cfg.model || ''); onConfigChange?.(cfg);
  };

  const loadConfig = async (opts) => {
    try { const res = await reqJson('GET', '/api/ai/config', null, Object.assign({ timeoutMs: TIMEOUT_FAST_MS }, opts || {})); if (res?.ok) { cfg = res; paintDrawerCfg(); } } catch {}
    return cfg;
  };
  const collectFormPayload = () => ({ provider: ui.provider ? ui.provider.value : 'deepseek', base_url: ui.baseUrl ? ui.baseUrl.value.trim() : '', model: currentModelId(), reasoning_effort: curEffort, api_key: ui.apiKey ? ui.apiKey.value.trim() : '' });
  const bindBtn = (btn, loadingMsg, fn) => btn?.addEventListener('click', async () => {
    btn.disabled = true; if (loadingMsg) setMsg(loadingMsg);
    try { await fn(); } catch (e) { setMsg('✗ ' + (e?.message || String(e)), 'err'); } finally { btn.disabled = false; }
  });

  ui.provider?.addEventListener('change', () => {
    const p = (cfg.presets || []).find((x) => x.id === ui.provider.value);
    detectedModels = []; manualMode = true;
    if (ui.modelFilter) ui.modelFilter.value = '';
    if (p && p.id !== 'custom') { if (ui.baseUrl) ui.baseUrl.value = p.base_url || ''; if (ui.model) ui.model.value = p.default_model || ''; }
    if (ui.apiKey && !cfg.has_key) ui.apiKey.placeholder = p?.key_optional ? '本地接口可留空' : '粘贴 API Key（本机 DPAPI 加密）';
    paintModelSelect(); paintEffortUi(currentModelId());
  });

  bindBtn(ui.btnDetect, '🔍 正在检测接口并读取可用模型…', async () => {
    const res = await reqJson('POST', '/api/ai/models', collectFormPayload(), { timeoutMs: TIMEOUT_DETECT_MS });
    detectedModels = Array.isArray(res.models) ? res.models : [];
    if (res.base_url && ui.baseUrl) ui.baseUrl.value = res.base_url;
    if (ui.modelFilter) ui.modelFilter.value = '';
    manualMode = !detectedModels.length;
    const cur = currentModelId(), pick = detectedModels.some((m) => m.id === cur) ? cur : (detectedModels[0]?.id || cur);
    if (pick && ui.model) ui.model.value = pick;
    paintModelSelect(pick);
    setMsg(`✓ ${res.detail || `检测到 ${detectedModels.length} 个模型`}，选好模型和思考强度后点「保存」`, 'ok');
    toast?.('✓ ' + (res.detail || '模型列表读取成功'));
  });

  ui.modelFilter?.addEventListener('input', () => paintModelSelect(currentModelId()));
  ui.modelSelect?.addEventListener('change', () => {
    const val = ui.modelSelect.value; manualMode = val === MANUAL_VAL;
    if (ui.model) { ui.model.hidden = !manualMode; if (manualMode) ui.model.focus(); else ui.model.value = val; }
    if (!manualMode) paintEffortUi(val);
  });
  ui.model?.addEventListener('input', () => paintEffortUi(ui.model.value.trim()));
  ui.effortSeg?.addEventListener('click', (ev) => {
    const btn = ev.target?.closest?.('button[data-effort]');
    if (!btn || btn.disabled) return;
    curEffort = btn.getAttribute('data-effort') || 'auto'; paintEffortUi(currentModelId());
  });

  bindBtn(ui.btnSave, '正在加密保存…', async () => {
    cfg = await reqJson('POST', '/api/ai/config', collectFormPayload(), { timeoutMs: TIMEOUT_FAST_MS });
    paintDrawerCfg(); setMsg('✓ 已加密保存，可用于随手问、复盘与识图', 'ok'); toast?.('✓ AI 模型配置已保存');
    try { document.dispatchEvent(new CustomEvent('panel:ai-config-updated', { detail: cfg })); } catch {}
  });
  bindBtn(ui.btnTest, '⚡ 正在测试当前模型与思考档位…', async () => {
    const res = await reqJson('POST', '/api/ai/test', collectFormPayload(), { timeoutMs: TIMEOUT_TEST_MS });
    setMsg('✓ ' + (res.detail || '连接成功'), 'ok'); toast?.('✓ ' + (res.detail || 'AI 接口测试通过'));
  });
  bindBtn(ui.btnClear, '', async () => {
    cfg = await reqJson('POST', '/api/ai/config', { clear_key: true }, { timeoutMs: TIMEOUT_FAST_MS });
    detectedModels = []; manualMode = true; paintDrawerCfg(); setMsg('已清除保存的 API Key', 'ok'); toast?.('已清除 API Key');
  });

  const mcpUrl = (typeof location !== 'undefined' && location.origin && location.origin !== 'null') ? (location.origin + '/mcp') : 'http://127.0.0.1:8810/mcp';
  if (ui.mcpUrl) ui.mcpUrl.textContent = mcpUrl;
  ui.btnMcpUrl?.addEventListener('click', async () => toast?.((await copyText(mcpUrl)) ? '✓ 已复制 MCP 地址' : '复制失败'));
  ui.btnMcpCfg?.addEventListener('click', async () => toast?.((await copyText(JSON.stringify({ mcpServers: { 'battle-panel': { type: 'streamableHttp', url: mcpUrl } } }, null, 2))) ? '✓ 已复制 MCP 客户端配置 JSON' : '复制失败'));

  return {
    getConfig: () => cfg, loadConfig,
    focusApiKey() {
      const fold = ui.fold || byId('ai-settings-fold');
      if (fold) fold.open = true;
      setTimeout(() => { (fold || ui.sec || byId('sec-ai-settings'))?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }); ui.apiKey?.focus(); }, 120);
    },
  };
}
