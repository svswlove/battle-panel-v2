// 侧边栏 AI 协作宿主（免 API Key）· 零消耗嗅探宿主、默认偏好切换、极轻口头门牌与只读 MCP 复制条
import { esc } from './shared/format.js';

const TIMEOUT_FAST_MS = 12000;

export function hostStatusMeta(host) {
  if (!host) return { dot: '⚪', text: '未检测到', short: '未选定', cls: '' };
  if (host.id === 'hana') return host.available ? { dot: '🟢', text: 'HANA 运行中', short: 'HANA 运行中', cls: 'is-ok' } : { dot: '⚪', text: host.reason || '未运行', short: 'HANA 未运行', cls: '' };
  if (host.tier === 1) {
    if (!host.available) return { dot: '⚪', text: '未检测到 CLI', short: `${host.label} 未安装`, cls: '' };
    return host.likely_authed ? { dot: '🟢', text: 'CLI 已就绪', short: `${host.label} 已就绪`, cls: 'is-ok' } : { dot: '🟡', text: '已安装 · 待登录', short: `${host.label} 待登录`, cls: 'is-warn' };
  }
  if (host.id === 'workbuddy') return { dot: '⚡', text: 'Workbuddy 本地半自动', short: 'Workbuddy 半自动', cls: 'is-ok' };
  return { dot: '🌐', text: '豆包 · 网页端', short: '豆包·网页端', cls: 'is-ok' };
}

export function initShellAiSettings({ reqJson, copyText, toast, onHostsChange }) {
  const byId = (id) => (typeof document !== 'undefined' ? document.getElementById(id) : null);
  const ui = {
    sec: byId('sec-ai-settings'), fold: byId('ai-settings-fold'), pill: byId('ai-status-pill'),
    hostList: byId('ai-host-list'), hanaWrap: byId('ai-hana-agent-wrap'), hanaSel: byId('ai-hana-agent'),
    btnRescan: byId('btn-ai-rescan'), btnLocator: byId('btn-ai-locator'), msg: byId('ai-msg'),
    mcpUrl: byId('ai-mcp-url'), btnMcpUrl: byId('btn-mcp-copy-url'), btnMcpCfg: byId('btn-mcp-copy-cfg'),
  };
  let snap = { hosts: [], by_id: {}, active_host_id: 'web_ai', active_host: null, preferred_host: '', preferred_hana_agent: '', recommended_host: 'web_ai' };
  let busy = false;

  const setMsg = (text, kind = '') => {
    if (!ui.msg) return;
    ui.msg.textContent = text || '';
    ui.msg.className = `msg${kind === 'err' ? ' err' : (kind === 'ok' ? ' ok' : '')}`;
  };
  const emitUpdated = () => {
    onHostsChange?.(snap);
    try { document.dispatchEvent(new CustomEvent('panel:ai-hosts-updated', { detail: snap })); } catch {}
  };
  const paintLocatorBtn = () => {
    if (!ui.btnLocator) return;
    const active = snap.active_host || (snap.by_id || {})[snap.active_host_id];
    const supported = !!active?.locator_supported;
    ui.btnLocator.disabled = busy || !supported;
    ui.btnLocator.textContent = !supported ? '📌 当前宿主无需门牌' : (active.locator_installed ? `🗑 卸载口头门牌（${active.label}）` : `📌 挂载极轻口头门牌（${active.label}）`);
  };
  const paintHosts = () => {
    const hosts = Array.isArray(snap.hosts) ? snap.hosts : [];
    const activeId = snap.active_host_id || snap.preferred_host || snap.recommended_host || 'web_ai';
    const active = snap.active_host || hosts.find((h) => h.id === activeId) || null;
    if (ui.pill) {
      const m = hostStatusMeta(active);
      ui.pill.textContent = active ? `${m.dot} ${m.short}` : '未选定';
      ui.pill.className = `ai-pill${m.cls === 'is-ok' ? ' is-ok' : ''}`;
    }
    if (ui.hostList) {
      ui.hostList.innerHTML = hosts.map((h) => {
        const m = hostStatusMeta(h), isOn = h.id === activeId, isPref = h.id === snap.preferred_host;
        const badge = isPref ? '默认' : (h.id === snap.recommended_host && !snap.preferred_host ? '推荐' : '');
        const locTag = h.locator_installed ? ' · 已挂门牌' : '';
        return `<button type="button" class="ai-host-card${isOn ? ' is-on' : ''}${h.available ? '' : ' is-off'}" data-host-id="${esc(h.id)}" aria-pressed="${isOn}"${busy || !h.available ? ' disabled' : ''}>`
          + `<span class="ai-host-top"><span class="ai-host-name">${esc(h.label)}</span><span class="ai-host-state">${esc(m.dot)} ${esc(m.text)}</span></span>`
          + `<span class="ai-host-sub">${esc(h.description || '')}${badge ? ` · ${badge}` : ''}${locTag}</span></button>`;
      }).join('');
    }
    const hanaHost = hosts.find((h) => h.id === 'hana');
    const agents = Array.isArray(hanaHost?.agents) ? hanaHost.agents : [];
    if (ui.hanaWrap && ui.hanaSel) {
      const showHana = !!(hanaHost?.available && activeId === 'hana' && agents.length > 0);
      ui.hanaWrap.hidden = !showHana;
      if (showHana) {
        ui.hanaSel.innerHTML = '<option value="">默认助手</option>' + agents.map((a) => `<option value="${esc(a.id)}">${esc(a.name || a.id)}</option>`).join('');
        ui.hanaSel.value = snap.preferred_hana_agent || '';
      }
    }
    paintLocatorBtn();
  };

  const loadHosts = async (opts) => {
    try {
      const res = await reqJson('GET', '/api/ai/hosts', null, { timeoutMs: TIMEOUT_FAST_MS, ...opts });
      if (res?.ok) { snap = res; paintHosts(); emitUpdated(); }
    } catch {}
    return snap;
  };
  const selectHost = async (hostId, extra = {}) => {
    if (busy) return;
    busy = true; paintHosts(); setMsg('正在保存默认 AI 协作宿主…');
    try {
      const res = await reqJson('POST', '/api/ai/hosts/select', { host_id: hostId, ...extra }, { timeoutMs: TIMEOUT_FAST_MS });
      if (res?.ok) {
        snap = res;
        const lbl = res.active_host?.label || hostId;
        const txt = extra.locator_action === 'install' ? `✓ 已为 ${lbl} 挂载极轻口头门牌（SKILL.md ≤30 行）` : (extra.locator_action === 'remove' ? `✓ 已卸载 ${lbl} 口头门牌` : `✓ 已切换默认宿主：${lbl}`);
        setMsg(txt, 'ok'); toast?.(txt); emitUpdated();
      }
    } catch (e) { setMsg(`✗ ${e?.message || String(e)}`, 'err'); }
    finally { busy = false; paintHosts(); }
  };

  ui.hostList?.addEventListener('click', (ev) => {
    const btn = ev.target?.closest?.('[data-host-id]');
    if (!btn || btn.disabled) return;
    const hid = btn.getAttribute('data-host-id') || '';
    if (hid) selectHost(hid, { preferred_hana_agent: hid === 'hana' ? (ui.hanaSel?.value || '') : '' });
  });
  ui.hanaSel?.addEventListener('change', () => selectHost('hana', { preferred_hana_agent: ui.hanaSel.value || '' }));
  ui.btnRescan?.addEventListener('click', async () => {
    if (busy) return;
    busy = true; setMsg('正在嗅探本机 AI 宿主…');
    try { await loadHosts(); setMsg('✓ 宿主状态已刷新', 'ok'); toast?.('✓ 已刷新本机 AI 宿主状态'); }
    finally { busy = false; paintHosts(); }
  });
  ui.btnLocator?.addEventListener('click', () => {
    const active = snap.active_host || (snap.by_id || {})[snap.active_host_id];
    if (!active?.locator_supported) return;
    selectHost(snap.preferred_host || snap.active_host_id, { locator_host: active.id, locator_action: active.locator_installed ? 'remove' : 'install' });
  });

  const mcpUrl = (typeof location !== 'undefined' && location.origin && location.origin !== 'null') ? `${location.origin}/mcp` : 'http://127.0.0.1:8810/mcp';
  if (ui.mcpUrl) ui.mcpUrl.textContent = mcpUrl;
  ui.btnMcpUrl?.addEventListener('click', async () => toast?.((await copyText(mcpUrl)) ? '✓ 已复制 MCP 地址' : '复制失败'));
  ui.btnMcpCfg?.addEventListener('click', async () => toast?.((await copyText(JSON.stringify({ mcpServers: { 'battle-panel': { type: 'streamableHttp', url: mcpUrl } } }, null, 2))) ? '✓ 已复制 MCP 客户端配置 JSON' : '复制失败'));

  return {
    getHosts: () => snap, loadHosts, loadConfig: loadHosts,
    focusHostPicker() {
      const fold = ui.fold || byId('ai-settings-fold');
      if (fold) fold.open = true;
      setTimeout(() => { (fold || ui.sec || byId('sec-ai-settings'))?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }); ui.hostList?.querySelector('button:not(:disabled)')?.focus?.(); }, 120);
    },
    focusApiKey() { this.focusHostPicker(); },
  };
}
