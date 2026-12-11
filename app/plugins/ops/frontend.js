// 后台卡片入口（原生 ES module，无构建）：动态四泳道关系图 + 故障波及条 + 排障详情面板 + 经典三表。
//
// 端点（ops 插件 mount=root，一律走绝对 /api/ 前缀）：
//   GET  /api/ops/topology[?refresh=1]  全站四泳道拓扑 + 故障波及 + 7 天热力 + Hana 班次
//   GET  /api/ops/pulse                 5 秒盘中轻量心跳脉动
//   GET  /api/ops/log?node_id=...       白名单脱敏只读日志尾部
//   GET  /api/ops.json[?refresh=1]      经典聚合快照（拓扑不可用时自动降级）
//   POST /api/ops/run {key}             手动触发数据类任务（红线任务严禁触发）
import { ensureOpsCss } from './frontend/css.js';
import {
  collectIncidentChain, computeSwimlaneLayout, expandHubArtifacts,
  filterGraph, isAbnormalNode, synthesizeTopologyFromOps,
} from './frontend/graph_layout.js';
import { createGraphRenderer } from './frontend/graph_render.js';
import {
  buildAgentContextMarkdown, copyPlainText, getNeighbors,
  renderCommandBar, renderIncidentStrip, renderInspector,
} from './frontend/inspector.js';
import { buildLogPlainText, createLogDrawerController } from './frontend/log_drawer.js';
import { createPulseController, formatAge } from './frontend/pulse.js';
import { renderAlerts, renderClassicTables } from './frontend/tables.js';

function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
function dash(v) { return v === null || v === undefined || v === '' ? '—' : String(v); }
function mkDiv(cls) { const el = document.createElement('div'); if (cls) el.className = cls; return el; }

export default {
  cards: [{
    id: 'ops.main',
    title: '后台',
    slot: 'main',
    order: 70,

    async mount(root, ctx) {
      ensureOpsCss();
      root.textContent = '';

      const card = mkDiv('ops-card');
      const cmd = mkDiv('ops-cmd pv-card');
      const body = mkDiv('ops-card');
      const incStrip = mkDiv();
      incStrip.hidden = true;
      const graphSection = mkDiv('ops-card');
      const graphHost = mkDiv();
      const inspectorEl = mkDiv();
      graphSection.append(graphHost, inspectorEl);
      const tablesSection = mkDiv('ops-card');

      body.append(incStrip, graphSection, tablesSection);
      card.append(cmd, body);
      root.append(card);

      this._el = { root, card, cmd, body, incStrip, graphSection, inspectorEl, tablesSection };
      this._ctx = ctx;
      this._dead = false;
      this._liveTimer = null;
      this._runTimers = new Set();
      this._topo = null;
      this._lastExpanded = null;
      this._st = {
        viewMode: 'all',
        filterMode: 'all',
        granularity: 'hubs',
        selectedId: null,
        activeIncidentId: null,
        runningKeys: new Set(),
        liveOn: false,
        pulseOn: false,
        pulseTip: '5 秒轻量心跳脉动',
        loading: false,
        msgText: '',
        msgCls: '',
      };

      this._log = createLogDrawerController({
        api: ctx.api,
        isDead: () => this._dead,
        onChange: () => this._renderInspectorOnly(),
      });

      this._pulse = createPulseController({
        api: ctx.api,
        isDead: () => this._dead,
        onBeats: (res, diff) => {
          if (this._graph) this._graph.applyPulseBeats(res.beats || {}, diff.changedIds);
          const selBeat = this._st.selectedId && res.beats ? res.beats[this._st.selectedId] : null;
          if (selBeat && this._el && this._el.inspectorEl) {
            const bEl = this._el.inspectorEl.querySelector('[data-ins-beat]');
            if (bEl && selBeat.age_s != null) bEl.textContent = `${formatAge(selBeat.age_s)}心跳`;
          }
        },
        onOpsMtimeChanged: () => {
          if (!this._dead && !this._st.loading) this._load(false, true).catch(() => {});
        },
        onStateChange: (ps) => {
          this._st.pulseOn = Boolean(ps.pulseOn);
          this._st.pulseTip = `${ps.inSession ? '交易时段' : '非交易时段'} · ${ps.lastTs ? `最近心跳 ${ps.lastTs}` : '点击切换 5s 心跳脉动'}`;
          this._renderCmd();
        },
      });

      this._graph = createGraphRenderer(graphHost, {
        onFilterChange: (mode) => {
          this._st.filterMode = mode || 'all';
          this._st.activeIncidentId = null;
          this._renderGraphAndInspector();
        },
        onGranularityChange: (gran) => {
          this._st.granularity = gran === 'artifacts' ? 'artifacts' : 'hubs';
          this._renderGraphAndInspector();
        },
        onSelectNode: (nid) => {
          this._st.activeIncidentId = null;
          if (this._st.selectedId !== (nid || null) && this._log) this._log.reset();
          this._st.selectedId = nid || null;
          this._syncSelection();
        },
        onClearSelection: () => {
          this._st.activeIncidentId = null;
          this._st.selectedId = null;
          if (this._log) this._log.reset();
          this._syncSelection();
        },
      });

      // 指挥条事件委托（仅绑一次）
      cmd.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        if (t.closest('[data-refresh]')) { this._load(true).catch(() => {}); return; }
        if (t.closest('[data-pulse-toggle]')) { if (this._pulse) this._pulse.toggle(); return; }
        if (t.closest('[data-live-toggle]')) { this._toggleLive(); return; }
        const vBtn = t.closest('[data-view]');
        if (vBtn) {
          this._st.viewMode = vBtn.getAttribute('data-view') || 'all';
          this._applyViewMode();
          this._renderCmd();
        }
      });

      // 主体事件委托（仅绑一次）
      body.addEventListener('click', (ev) => {
        const t = ev.target;
        if (!t || !t.closest) return;
        const runBtn = t.closest('[data-run]');
        if (runBtn) { this._runTask(runBtn.getAttribute('data-run'), runBtn).catch(() => {}); return; }
        const incBtn = t.closest('[data-incident-id]');
        if (incBtn) { this._selectIncident(incBtn.getAttribute('data-incident-id')); return; }
        const selBtn = t.closest('[data-select-node]');
        if (selBtn) { const id = selBtn.getAttribute('data-select-node'); if (id) this._focusNode(id); return; }
        if (t.closest('[data-copy-ctx]')) { this._copySelectedContext(); return; }
        const openLogBtn = t.closest('[data-open-log]');
        if (openLogBtn && this._log) { this._openLogFromBtn(openLogBtn); return; }
        const logFileBtn = t.closest('[data-log-file]');
        if (logFileBtn && this._log) { this._log.load({ file: logFileBtn.getAttribute('data-log-file') || '' }).catch(() => {}); return; }
        const logLinesBtn = t.closest('[data-log-lines]');
        if (logLinesBtn && !logLinesBtn.hasAttribute('data-open-log') && this._log) {
          this._log.load({ lines: Number(logLinesBtn.getAttribute('data-log-lines') || 40) }).catch(() => {});
          return;
        }
        if (t.closest('[data-log-refresh]') && this._log) { this._log.load({}).catch(() => {}); return; }
        if (t.closest('[data-log-close]') && this._log) { this._log.close(); return; }
        if (t.closest('[data-log-copy]') && this._log) {
          copyPlainText(buildLogPlainText(this._log.getState()))
            .then(() => this._setMsg('已复制日志内容', 'ok'))
            .catch(() => this._setMsg('复制失败，请检查浏览器剪贴板权限', 'err'));
          return;
        }
        const jumpBtn = t.closest('[data-jump-card]');
        if (jumpBtn) { this._jumpToCard(jumpBtn.getAttribute('data-jump-card'), jumpBtn.getAttribute('data-plugin-id')); return; }
        const row = t.closest('tr[data-focus-node]');
        if (row) { const id = row.getAttribute('data-focus-node'); if (id) this._focusNode(id); }
      });

      await this._load(false);
      if (!this._dead && this._pulse) {
        this._pulse.pollOnce({ autoStartIfSession: true }).catch(() => {});
      }
    },

    async unmount() {
      this._dead = true;
      if (this._liveTimer) { clearInterval(this._liveTimer); this._liveTimer = null; }
      if (this._runTimers) {
        for (const tid of this._runTimers) clearTimeout(tid);
        this._runTimers.clear();
      }
      if (this._pulse) { this._pulse.destroy(); this._pulse = null; }
      if (this._log) { this._log.reset(); this._log = null; }
      if (this._graph) { this._graph.destroy(); this._graph = null; }
      this._ctx = null;
      this._el = null;
      this._topo = null;
      this._lastExpanded = null;
    },

    async refresh() {
      if (this._dead || !this._ctx) return;
      await this._load(true);
    },

    async _load(force, silent = false, opts = {}) {
      if (this._dead || !this._ctx) return;
      if (!silent) {
        this._st.loading = true;
        this._setMsg('加载中…', '');
        this._renderCmd();
      }

      let topo = null;
      try {
        topo = await this._ctx.api.get('/api/ops/topology' + (force ? '?refresh=1' : ''));
      } catch (e) {
        if (this._dead) return;
        try {
          const opsDoc = await this._ctx.api.get('/api/ops.json' + (force ? '?refresh=1' : ''));
          if (this._dead) return;
          if (!opsDoc || opsDoc.error) { this._st.loading = false; this._setMsg('', ''); this._renderUnavailable(opsDoc); return; }
          topo = synthesizeTopologyFromOps(opsDoc);
        } catch (e2) {
          if (this._dead) return;
          this._st.loading = false;
          this._setMsg('读取失败：' + (e2 && e2.message ? e2.message : e2), 'err');
          this._renderUnavailable({ error: String(e2 && e2.message ? e2.message : e2) });
          return;
        }
      }
      if (this._dead) return;
      this._st.loading = false;
      if (!topo || topo.error) { this._setMsg('', ''); this._renderUnavailable(topo); return; }

      this._topo = topo;
      const meta = topo.meta || {};
      const rf = meta._refresh || (topo.ops && topo.ops._refresh);
      if (rf && rf.ok === false) {
        this._setMsg('重算失败，显示旧快照（' + dash(meta.updated_at) + '）：' + (rf.detail || '未知原因'), 'err');
      } else if (!opts.preserveMsg) {
        this._setMsg(topo._fallback ? '拓扑降级模式 · 更新 ' + dash(meta.updated_at) : '更新 ' + dash(meta.updated_at), topo._fallback ? '' : 'ok');
      }
      this._renderAll();
    },

    _toggleLive() {
      this._st.liveOn = !this._st.liveOn;
      if (this._liveTimer) { clearInterval(this._liveTimer); this._liveTimer = null; }
      if (this._st.liveOn) {
        this._liveTimer = setInterval(() => {
          if (this._dead) return;
          this._load(false).catch(() => {});
        }, 30000);
      }
      this._renderCmd();
    },

    _setMsg(text, cls) {
      this._st.msgText = text || '';
      this._st.msgCls = cls || '';
      const msgEl = this._el && this._el.cmd && this._el.cmd.querySelector('.ops-msg');
      if (msgEl) {
        msgEl.textContent = this._st.msgText;
        msgEl.className = 'ops-msg' + (this._st.msgCls ? ' ' + this._st.msgCls : '');
      }
    },

    _renderUnavailable(d) {
      if (!this._el) return;
      this._el.incStrip.hidden = true;
      this._el.graphSection.hidden = true;
      this._el.tablesSection.hidden = false;
      this._el.tablesSection.innerHTML = '';
      const box = mkDiv('ops-red-card');
      box.innerHTML = '<h3>后台状态不可用</h3><div class="kv">' + esc((d && (d.error || d.detail)) || '未知') + '</div>';
      this._el.tablesSection.append(box);
      this._renderCmd();
    },

    _renderAll() {
      this._applyViewMode();
      this._renderCmd();
      this._renderGraphAndInspector();
      this._renderTables();
    },

    _applyViewMode() {
      if (!this._el) return;
      const m = this._st.viewMode;
      const showGraph = m === 'all' || m === 'graph';
      const showTables = m === 'all' || m === 'tables';
      this._el.graphSection.hidden = !showGraph;
      const hasInc = this._topo && Array.isArray(this._topo.incidents) && this._topo.incidents.length > 0;
      this._el.incStrip.hidden = !(showGraph && hasInc);
      this._el.tablesSection.hidden = !showTables;
    },

    _renderCmd() {
      if (!this._el) return;
      renderCommandBar(this._el.cmd, { topo: this._topo, ...this._st });
    },

    _currentExpandedGraph() {
      const topo = this._topo || {};
      return expandHubArtifacts(topo.nodes || [], topo.edges || [], this._st.granularity);
    },

    _stripOpts() {
      const logState = this._log ? this._log.getState() : null;
      return {
        nodes: (this._topo && this._topo.nodes) || [],
        meta: (this._topo && this._topo.meta) || {},
        runningKeys: this._st.runningKeys,
        activeLogNodeId: logState && logState.open ? logState.nodeId : '',
      };
    },

    _renderGraphAndInspector() {
      if (!this._topo || !this._graph || !this._el) return;
      const expanded = this._currentExpandedGraph();
      const abnormalCount = expanded.nodes.filter(isAbnormalNode).length;
      const filtered = filterGraph(expanded.nodes, expanded.edges, this._st.filterMode);
      const layout = computeSwimlaneLayout(filtered.nodes, filtered.edges, this._topo.lanes);
      this._lastExpanded = expanded;

      const incidents = this._topo.incidents || [];
      renderIncidentStrip(this._el.incStrip, incidents, this._st.activeIncidentId, this._stripOpts());
      const activeInc = incidents.find((x) => x.id === this._st.activeIncidentId) || null;
      const incHighlight = activeInc ? collectIncidentChain(activeInc, filtered.nodes, filtered.edges) : null;

      this._graph.update({
        layout,
        selectedId: this._st.selectedId,
        incidentHighlight: incHighlight,
        filterMode: this._st.filterMode,
        granularity: this._st.granularity,
        abnormalCount,
      });

      this._renderInspectorOnly();
    },

    _renderInspectorOnly() {
      if (!this._topo || !this._el) return;
      const expanded = this._lastExpanded || this._currentExpandedGraph();
      const selNode = expanded.nodes.find((n) => n.id === this._st.selectedId) || null;
      renderInspector(this._el.inspectorEl, selNode, expanded.nodes, expanded.edges, this._topo.meta || {}, {
        logState: this._log ? this._log.getState() : null,
        beats: this._pulse ? this._pulse.getState().beats : null,
        runningKeys: this._st.runningKeys,
      });
    },

    _syncSelection() {
      if (!this._topo || !this._graph || !this._el) return;
      const expanded = this._lastExpanded || this._currentExpandedGraph();
      const incidents = this._topo.incidents || [];
      renderIncidentStrip(this._el.incStrip, incidents, this._st.activeIncidentId, this._stripOpts());
      const activeInc = incidents.find((x) => x.id === this._st.activeIncidentId) || null;
      const incHighlight = activeInc ? collectIncidentChain(activeInc, expanded.nodes, expanded.edges) : null;
      this._graph.setSelection(this._st.selectedId, incHighlight);
      this._renderInspectorOnly();
    },

    _renderTables() {
      if (!this._el || !this._topo) return;
      const opsDoc = this._topo.ops || {};
      const opts = this._stripOpts();
      const frag = document.createDocumentFragment();
      frag.append(renderAlerts(opsDoc, opts));
      frag.append(renderClassicTables(opsDoc, this._topo.nodes || [], opts));
      this._el.tablesSection.textContent = '';
      this._el.tablesSection.append(frag);
    },

    _selectIncident(incId) {
      if (!this._topo) return;
      if (this._st.activeIncidentId === incId) {
        this._st.activeIncidentId = null;
        this._st.selectedId = null;
        this._syncSelection();
        return;
      }
      const inc = (this._topo.incidents || []).find((x) => x.id === incId);
      if (!inc) return;
      this._st.activeIncidentId = inc.id;
      this._st.selectedId = inc.root_node_id || null;
      if (this._st.filterMode !== 'all' && this._st.filterMode !== 'abnormal') {
        this._st.filterMode = 'all';
        this._renderGraphAndInspector();
      } else {
        this._syncSelection();
      }
      if (this._st.selectedId && this._graph) this._graph.focusNode(this._st.selectedId);
    },

    _focusNode(nodeId) {
      this._st.activeIncidentId = null;
      if (this._st.selectedId !== nodeId && this._log) this._log.reset();
      this._st.selectedId = nodeId;
      if (this._st.viewMode === 'tables') {
        this._st.viewMode = 'all';
        this._applyViewMode();
        this._renderCmd();
      }
      if (this._st.filterMode !== 'all') {
        this._st.filterMode = 'all';
        this._renderGraphAndInspector();
      } else {
        this._syncSelection();
      }
      if (this._graph) {
        this._graph.focusNode(nodeId);
        if (this._el && this._el.graphSection.scrollIntoView) {
          this._el.graphSection.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        }
      }
    },

    _copySelectedContext() {
      if (!this._topo || !this._st.selectedId) return;
      const expanded = this._lastExpanded || this._currentExpandedGraph();
      const node = expanded.nodes.find((n) => n.id === this._st.selectedId);
      if (!node) return;
      const neighbors = getNeighbors(node.id, expanded.nodes, expanded.edges);
      copyPlainText(buildAgentContextMarkdown(node, this._topo.meta || {}, neighbors))
        .then(() => this._setMsg('已复制排障上下文（Markdown）', 'ok'))
        .catch(() => this._setMsg('复制失败，请检查浏览器剪贴板权限', 'err'));
    },

    _jumpToCard(cardKey, pluginIdAttr) {
      if (!cardKey && !pluginIdAttr) return;
      const parts = cardKey && cardKey.indexOf('::') >= 0 ? cardKey.split('::') : null;
      const pluginId = pluginIdAttr || (parts ? parts[0] : '');
      const cardId = parts ? (parts[1] || '') : (cardKey || '');
      document.dispatchEvent(new CustomEvent('panel:open-card', {
        detail: { cardId: cardId || null, pluginId: pluginId || null }, cancelable: true, bubbles: true,
      }));
    },

    _openLogFromBtn(btn) {
      if (!this._log) return;
      const targetNid = btn.getAttribute('data-open-log') || '';
      const expanded = this._lastExpanded || this._currentExpandedGraph();
      const hasNode = targetNid && expanded.nodes.some((n) => n.id === targetNid);
      const focusNid = hasNode ? targetNid : (targetNid.startsWith('hana:') ? 'entry:hana_jobs' : '');
      if (focusNid && this._st.selectedId !== focusNid) {
        this._st.selectedId = focusNid;
        if (this._st.viewMode === 'tables') { this._st.viewMode = 'all'; this._applyViewMode(); this._renderCmd(); }
        this._syncSelection();
        if (this._graph) this._graph.focusNode(focusNid);
      }
      this._log.load({ nodeId: targetNid, title: btn.getAttribute('data-log-title') || '', lines: Number(btn.getAttribute('data-log-lines') || 40) }).catch(() => {});
      if (this._el && this._el.inspectorEl && this._el.inspectorEl.scrollIntoView) {
        this._el.inspectorEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    },

    _scheduleRunPoll(name, delayMs, finalPoll) {
      const tid = setTimeout(() => {
        this._runTimers.delete(tid);
        if (this._dead) return;
        if (finalPoll) this._st.runningKeys.delete(name);
        this._load(true, true, { preserveMsg: !finalPoll }).catch(() => {});
      }, delayMs);
      this._runTimers.add(tid);
    },

    async _runTask(name, btn) {
      if (this._dead || !this._ctx || !name) return;
      if (this._st.runningKeys.has(name)) return;
      if (!confirm('确认重跑 / 手动更新「' + name + '」？将立即触发该非红线数据维护任务（幂等，可重入）。')) return;
      this._st.runningKeys.add(name);
      if (btn) { btn.disabled = true; btn.textContent = '重跑中…'; }
      this._setMsg('正在触发重跑 ' + name + '…', '');
      this._renderAll();
      let x = null;
      try {
        x = await this._ctx.api.post('/api/ops/run', { key: name });
      } catch (e) {
        if (!this._dead) {
          this._st.runningKeys.delete(name);
          this._setMsg('触发失败：' + (e && e.message ? e.message : e), 'err');
          this._renderAll();
        }
        return;
      }
      if (this._dead) return;
      if (x && x.ok) {
        this._setMsg('✅ ' + (x.message || ('已触发 ' + name + '，自动轮询刷新中…')), 'ok');
        this._scheduleRunPoll(name, 2500, false);
        this._scheduleRunPoll(name, 7000, true);
      } else {
        this._st.runningKeys.delete(name);
        this._setMsg('⚠ ' + ((x && (x.message || x.detail)) || JSON.stringify(x)), 'err');
        this._renderAll();
        this._scheduleRunPoll(name, 3000, true);
      }
    },
  }],
};
