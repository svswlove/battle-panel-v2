// 完美图初筛插件前端（纯量价阶段一匹配度 + 阶段二外置择时交通灯/v6排雷叠加，零裸色值）
const TABS = [
  ['B1', 'B1 候选区间'], ['B2', 'B2 确认大阳'], ['B3', 'B3 缩量中继'],
  ['BRICK', '砖型图三定式'], ['NEEDLE', '主升单针'], ['RESONANCE', '共振精选'],
];

const CSS = `
.pc-wrap,.pc-body{display:flex;flex-direction:column;gap:10px}.pc-wrap{padding:12px 14px;color:var(--fg);font-size:13px}
.pc-head,.pc-banner{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px}
.pc-meta,.pc-banner-l,.pc-ctrl{display:flex;flex-wrap:wrap;align-items:center;gap:10px;font-size:12px}.pc-meta{color:var(--dim)}
.pc-meta strong,.pc-empty-title{color:var(--fg-strong)}
.pc-banner{padding:8px 12px;border-radius:var(--radius-md);border:1px solid var(--line);background:var(--card2);font-size:12px}
.pc-banner.is-green{background:var(--up-bg);border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.pc-banner.is-yellow{background:var(--warn-bg);border-color:color-mix(in srgb,var(--warn-solid) 48%,transparent)}
.pc-banner.is-red{background:var(--danger-bg);border-color:color-mix(in srgb,var(--danger-solid) 48%,transparent)}
.pc-light{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:var(--radius-pill);font-weight:700;font-size:11.5px;border:1px solid transparent}
.pc-banner.is-green .pc-light{background:color-mix(in srgb,var(--up-solid) 20%,var(--card));color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 45%,transparent)}
.pc-banner.is-yellow .pc-light{background:color-mix(in srgb,var(--warn-solid) 20%,var(--card));color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 45%,transparent)}
.pc-banner.is-red .pc-light{background:color-mix(in srgb,var(--danger-solid) 20%,var(--card));color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger-solid) 48%,transparent)}
.pc-banner-note{font-size:11px;color:var(--dim)}
.pc-badge{display:inline-flex;align-items:center;padding:1px 7px;border-radius:var(--radius-pill);font-size:11px;font-weight:600;background:var(--accent-bg);color:var(--accent-ink,var(--accent));border:1px solid color-mix(in srgb,var(--accent-solid) 35%,transparent);white-space:nowrap}
.pc-badge.res{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 45%,transparent)}
.pc-badge.dirty{background:var(--danger-bg);color:var(--danger-ink,var(--danger));border-color:color-mix(in srgb,var(--danger-solid) 48%,transparent)}
.pc-badge.ml{background:var(--up-bg);color:var(--up-ink,var(--up));border-color:color-mix(in srgb,var(--up-solid) 42%,transparent)}
.pc-badge.mut{background:var(--card2);color:var(--dim);border-color:var(--line-soft)}
.pc-stamp{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:var(--radius-sm);font-size:11.5px;font-weight:700;font-variant-numeric:tabular-nums;border:1px solid transparent;white-space:nowrap}
.pc-stamp.is-s{background:var(--warn-bg);color:var(--warn-ink,var(--warn));border-color:color-mix(in srgb,var(--warn-solid) 60%,transparent)}
.pc-stamp.is-a{background:transparent;color:var(--accent-ink,var(--accent));border-color:color-mix(in srgb,var(--accent-solid) 52%,transparent);font-weight:600}
.pc-stamp.is-n{background:var(--card2);color:var(--dim);border-color:var(--line-soft);font-weight:500}
.pc-tabs{display:flex;flex-wrap:wrap;gap:6px;border-bottom:1px solid var(--line-soft);padding-bottom:8px}
.pc-tab{padding:6px 12px;border-radius:var(--radius-sm);border:1px solid var(--line);background:transparent;color:var(--fg);cursor:pointer;font-size:12px;font-weight:600}
.pc-tab:hover{border-color:var(--accent);background:var(--card2)}.pc-tab.active{background:var(--accent-bg);color:var(--accent-ink,var(--accent));border-color:var(--accent)}
.pc-ctrl label{display:inline-flex;align-items:center;gap:4px;cursor:pointer}
.pc-ctrl input[type="text"]{padding:4px 8px;border-radius:var(--radius-sm);border:1px solid var(--line);background:var(--card2);color:var(--fg);width:148px}
.pc-grid{display:grid;grid-template-columns:1fr 350px;gap:12px;align-items:start}@media (max-width:1100px){.pc-grid{grid-template-columns:1fr}}
.pc-tbl-wrap{overflow:auto;max-height:70vh;border:1px solid var(--line-soft);border-radius:var(--radius-md);background:var(--card)}
.pc-tbl{width:100%;border-collapse:collapse;font-size:12px}.pc-tbl th,.pc-tbl td{padding:7px 8px;border-bottom:1px solid var(--line-soft);text-align:left;white-space:nowrap}
.pc-tbl th{position:sticky;top:0;background:var(--card2);z-index:2;font-weight:600;color:var(--dim)}
.pc-tbl tr:hover{background:var(--card2);cursor:pointer}.pc-tbl tr.sel{background:var(--accent-bg)}
.pc-detail{border:1px solid var(--line-soft);border-radius:var(--radius-md);padding:12px;background:var(--card)}
.pc-dim-row{display:flex;align-items:center;gap:8px;margin:5px 0;font-size:12px}.pc-dim-lab{width:84px;color:var(--dim)}
.pc-dim-bar{flex:1;height:7px;border-radius:4px;background:var(--card2);overflow:hidden}.pc-dim-fill{height:100%;background:var(--accent)}
.pc-twin{padding:6px 8px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);margin-top:6px;display:flex;justify-content:space-between;align-items:center;cursor:pointer}
.pc-twin:hover{border-color:var(--accent);background:var(--accent-bg)}
.pc-ext-box{margin-top:12px;padding:8px 10px;border-radius:var(--radius-sm);background:var(--card2);border:1px solid var(--line-soft);font-size:11.5px;display:flex;flex-direction:column;gap:5px}
.pc-ext-box.is-trap{border-color:color-mix(in srgb,var(--danger-solid) 55%,transparent);background:var(--danger-bg)}
.pc-v6-cell{display:inline-flex;align-items:center;gap:4px;flex-wrap:nowrap}.pc-up{color:var(--up)}.pc-dn{color:var(--down)}.pc-mut{color:var(--dim)}
.pc-empty{padding:24px;text-align:center;color:var(--dim)}.pc-empty-title{font-size:14px;font-weight:700}
.pc-empty-box{display:flex;flex-direction:column;align-items:center;gap:10px;padding:28px 20px;border-radius:var(--radius-md);border:1px dashed var(--line);background:var(--card);text-align:center;color:var(--dim)}
.pc-refresh-btn{display:inline-flex;align-items:center;gap:5px;padding:4px 11px;border-radius:var(--radius-pill);border:1px solid color-mix(in srgb,var(--accent-solid) 48%,var(--line));background:var(--accent-bg);color:var(--accent-ink,var(--accent));font-family:inherit;font-size:12px;font-weight:600;cursor:pointer;white-space:nowrap;transition:border-color var(--fx-fast) var(--ease-standard),background var(--fx-fast) var(--ease-standard),transform var(--fx-fast) var(--ease-press)}
.pc-refresh-btn:hover:not(:disabled){border-color:var(--accent);background:color-mix(in srgb,var(--accent-solid) 20%,var(--card))}
.pc-refresh-btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}.pc-refresh-btn:active:not(:disabled){transform:scale(.98)}.pc-refresh-btn:disabled{opacity:.6;cursor:wait}
`;

const esc = (s) => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

function fmtMatchStamp(score) {
  const v = Number(score || 0);
  if (v >= 85) return `<span class="pc-stamp is-s">✦ 完美图 ${v.toFixed(1)}%</span>`;
  if (v >= 75) return `<span class="pc-stamp is-a">◇ 准完美 ${v.toFixed(1)}%</span>`;
  return `<span class="pc-stamp is-n">${v.toFixed(1)}%</span>`;
}

function buildTrafficLight(panicDoc, regimeDoc, breadthDoc) {
  const panicRaw = panicDoc && (panicDoc.panic ?? panicDoc.score ?? panicDoc.latest?.panic);
  const panicVal = panicRaw != null && isFinite(Number(panicRaw)) ? Number(panicRaw) : null;
  const panicState = panicDoc?.state || panicDoc?.latest?.state || '';
  const regState = regimeDoc?.state || '';
  const bRatio = breadthDoc?.market?.ratio != null ? Number(breadthDoc.market.ratio) : null;

    let [cls, light, desc] = ['', '择时数据暂缺', '阶段一纯量价形态匹配不受影响'];
  if (panicVal != null) {
    [cls, light, desc] = panicVal >= 70
      ? (regState === '多'
        ? ['is-green', '绿灯 · 顺风窗口', '广度温度计 ≥70 且全A AMV 多头（4折WF双时期顺风区）']
        : ['is-yellow', '黄灯 · 广度脉冲', '广度 ≥70 但全A AMV 体制未翻多，精选主线控仓'])
      : (panicVal < 40
        ? ['is-red', '红灯 · 冰点逆风', '广度温度计 <40（4折WF逆风区，谨防盲目抄飞刀）']
        : ['is-yellow', '黄灯 · 中性震荡', '40 ≤ 广度 < 70，优选 S/A 主线并避开 v6 硬排雷红灯']);
  } else if (regState) {
    [cls, light, desc] = [regState === '多' ? 'is-green' : 'is-yellow', regState === '多' ? '绿灯 · AMV多头' : '黄灯 · AMV空头防御', '广度温度计未就绪，按全A AMV体制参考'];
  }
  const metrics = [
    panicVal != null && `广度温度计 <strong>${panicVal.toFixed(1)}</strong>${panicState ? ` (${esc(panicState)})` : ''}`,
    regState && `全A AMV体制 <strong>${esc(regState)}</strong>`,
    bRatio != null && isFinite(bRatio) && `AMV≥MA10广度 <strong>${(bRatio * 100).toFixed(1)}%</strong>`,
  ].filter(Boolean);
  return `<div class="pc-banner ${cls}">
    <div class="pc-banner-l"><span class="pc-light">${esc(light)}</span><span>${esc(desc)}</span>${metrics.length ? `<span class="pc-mut">｜ ${metrics.join(' · ')}</span>` : ''}</div>
    <span class="pc-banner-note">阶段二外置择时参考 · 绝不改变阶段一纯量价匹配度</span>
  </div>`;
}

function mountCard(container, ctx) {
  if (!document.getElementById('pc-style-tag')) {
    const st = document.createElement('style');
    st.id = 'pc-style-tag';
    st.textContent = CSS;
    document.head.appendChild(st);
  }
  const apiGet = (url) => (ctx?.api?.get ? ctx.api.get(url) : fetch(url).then((r) => (r.ok ? r.json() : null))).catch(() => null);
  const apiPost = (url, body) => (ctx?.api?.post ? ctx.api.post(url, body)
    : fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) }).then((r) => r.json()));
  const emitToast = (text) => text && typeof CustomEvent === 'function' && typeof document !== 'undefined'
    && document.dispatchEvent(new CustomEvent('panel:toast', { detail: { text } }));

  const state = {
    tab: 'B1', minScore: 70, excludeDirty: true, excludeV6Bad: false, mainlineSAOnly: false,
    query: '', meta: null, rows: [], selected: null, panic: null, regime: null, breadth: null,
    hints: null, refreshing: false,
  };
  container.innerHTML = '<div class="pc-wrap"><div class="pc-head"><div class="pc-head-title" style="font-weight:700;font-size:15px">纯量价「完美图」多策略初筛</div><div class="pc-meta"></div></div><div class="pc-body"></div></div>';
  const metaEl = container.querySelector('.pc-meta');
  const bodyEl = container.querySelector('.pc-body');

  let loadDone = false, unmounted = false, pollTimer = null;
  const loadTimer = setTimeout(() => {
    if (!loadDone && !unmounted && bodyEl) bodyEl.innerHTML = '<div class="pc-empty">正在加载纯量价完美图引擎快照...</div>';
  }, 260);
  const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
  const redraw = (avail) => (avail ? render() : renderMissing());
  const bindRefresh = () => container.querySelectorAll('[data-pc-refresh]').forEach((b) => b.addEventListener('click', triggerRefresh));

  function renderMissing() {
    if (unmounted || !bodyEl) return;
    const dis = state.refreshing ? ' disabled' : '';
    if (metaEl) metaEl.innerHTML = `<button type="button" class="pc-refresh-btn" data-pc-refresh="1"${dis}>${state.refreshing ? '计算中…' : '↻ 立即生成'}</button>`;
    bodyEl.innerHTML = `<div class="pc-empty-box"><div class="pc-empty-title">纯量价完美图产物尚未生成</div>`
      + `<div>${esc(state.meta?.reason || '基于本地 K 线库纯 CPU 推理，约 4–5 秒即可生成全市场完美图快照')}</div>`
      + `<button type="button" class="pc-refresh-btn" data-pc-refresh="1"${dis}>${state.refreshing ? '本地计算中，请稍候…' : '✦ 立即生成完美图'}</button></div>`;
    bindRefresh();
  }

  async function triggerRefresh() {
    if (unmounted || state.refreshing) return;
    const scriptKey = state.meta?.refresh_script || 'perfect_chart_refresh';
    const baseMtime = state.meta?.mtime || 0;
    const wasAvail = !!state.meta?.available;
    state.refreshing = true;
    redraw(wasAvail);
    let res = null;
    try {
      res = await apiPost('/api/shell/run-script', { name: scriptKey });
    } catch (err) {
      state.refreshing = false;
      emitToast('完美图生成未启动：' + (err?.message || String(err)));
      return redraw(wasAvail);
    }
    if (!res || (!res.ok && res.reason !== 'busy')) {
      state.refreshing = false;
      emitToast('完美图生成未启动：' + (res?.detail || res?.message || '请求失败'));
      return redraw(wasAvail);
    }
    emitToast(res.reason === 'busy' ? '完美图正在后台计算中，请稍候…' : '已启动本地完美图推理（约 4–5 秒），完成后自动刷新…');
    stopPoll();
    const startedAt = Date.now();
    pollTimer = setInterval(async () => {
      if (unmounted) return stopPoll();
      const m = await apiGet('/api/p/perfect_chart/meta');
      if (unmounted) return stopPoll();
      if (m?.available && (!wasAvail || Number(m.mtime || 0) > Number(baseMtime || 0))) {
        stopPoll();
        state.refreshing = false;
        state.meta = m;
        emitToast(`完美图快照已更新（${m.asof || ''} · 覆盖 ${m.universe_scored || 0} 只）`);
        return loadRows();
      }
      if (Date.now() - startedAt > 90000) {
        stopPoll();
        state.refreshing = false;
        emitToast('完美图计算耗时较长，请稍后手动刷新页面查看');
        redraw(wasAvail);
      }
    }, 1200);
  }

  async function loadAll() {
    try {
      const [meta, panic, regime, breadth, hints] = await Promise.all(['/api/p/perfect_chart/meta', '/api/panic', '/api/p/amv/regime', '/api/p/amv/breadth', '/api/p/score/hints_map'].map(apiGet));
      loadDone = true; clearTimeout(loadTimer);
      if (unmounted) return;
      Object.assign(state, { meta, panic, regime, breadth, hints: hints?.available && hints.map ? hints : null });
      if (!meta?.available) return renderMissing();
      await loadRows();
    } catch (err) {
      loadDone = true; clearTimeout(loadTimer);
      if (!unmounted && bodyEl) bodyEl.innerHTML = `<div class="pc-empty">加载失败：${esc(err)}</div>`;
    }
  }
  async function loadRows() {
    const data = await apiGet('/api/p/perfect_chart/rows?' + new URLSearchParams({ strategy: state.tab, min_score: String(state.minScore), exclude_dirty: state.excludeDirty ? '1' : '0', limit: '200' }));
    state.rows = Array.isArray(data?.rows) ? data.rows : [];
    state.selected = state.rows.find((x) => x.code6 === state.selected?.code6) || state.rows[0] || null;
    render();
  }

  function v6InfoOf(code6) {
    if (!state.hints) return null;
    const h = state.hints.map[code6];
    const mg = state.hints.mainline_grades?.[code6] || '';
    const v7 = state.hints.v7_shadow?.[code6] || null;
    if (!h) return { score: null, grade: '', bads: [], mg, v7, hasBad: false };
    const bads = (Array.isArray(h[2]) ? h[2] : []).filter((a) => a?.[0] === 'bad' && a[1]).map((a) => String(a[1]));
    return {
      score: h[5] != null ? Number(h[5]) : null, grade: h[6] ? String(h[6]) : '',
      bads, mg, v7, hasBad: bads.length > 0 || Number(h[0]) === 0 || String(h[9] || '') === 'red',
    };
  }

  function renderDetail(row) {
    if (!row) return '<div class="pc-empty">点击左侧标的查看五维纯量价美学与历史金标孪生</div>';
    const strat = state.tab === 'RESONANCE' ? row.best_strategy : state.tab;
    const ru = row.rulers?.[strat] || {};
    const scVal = Number(ru.score ?? row.best_score ?? 0);
    const dimHtml = Object.entries(row.dims_5d || {}).map(([k, val]) => {
      const v = Number(val || 0);
      return `<div class="pc-dim-row"><span class="pc-dim-lab">${esc(k)}</span><div class="pc-dim-bar"><div class="pc-dim-fill" style="width:${Math.max(0, Math.min(100, v))}%"></div></div><span>${v.toFixed(0)}</span></div>`;
    }).join('');
    const twins = (ru.twins_top3 || []).map((tw) => `<div class="pc-twin" data-ctx="stock" data-code="${esc(tw.code6)}" data-name="${esc(tw.name)}" data-open-kline="${esc(tw.code6)}" data-open-name="${esc(tw.name)}">
      <div><strong>${esc(tw.name)}</strong> <span class="pc-mut">${esc(tw.code6)}</span><br/><span class="pc-mut" style="font-size:11px">${esc(tw.anchor_date)} · ${esc(tw.sub_prototype)}</span></div>
      <span class="pc-badge">sim ${(Number(tw.sim || 0) * 100).toFixed(0)}%</span></div>`).join('')
      || '<div class="pc-mut" style="font-size:12px;margin-top:6px">暂无同策略孪生记录</div>';
    const chainParts = [row.confirmed_b1_date && `回溯确认 B1: ${row.confirmed_b1_date}`, row.anchor_b2_date && `前序锚点 B2: ${row.anchor_b2_date}`].filter(Boolean);
    const v6 = v6InfoOf(row.code6);
    let extHtml = '';
    if (v6 && (v6.score != null || v6.mg || v6.v7)) {
      const isTrap = scVal >= 75 && v6.hasBad;
      const v6Txt = v6.score != null ? `v6综合 <strong>${v6.score.toFixed(1)} (${esc(v6.grade)})</strong>` : 'v6综合 —';
      const v7Txt = Array.isArray(v6.v7) && v6.v7[0] != null ? ` · <span class="pc-mut">v7影子 ${Number(v6.v7[0]).toFixed(1)} (${esc(v6.v7[1] || '')})</span>` : '';
      const mlTxt = v6.mg ? ` <span class="pc-badge ${v6.mg === 'S' || v6.mg === 'A' ? 'ml' : 'mut'}">${esc(v6.mg)}主线</span>` : '';
      const badTxt = v6.bads.length ? `<div style="display:flex;gap:4px;flex-wrap:wrap">${v6.bads.map((b) => `<span class="pc-badge dirty">${esc(b)}</span>`).join('')}</div>` : '';
      const trapWarn = isTrap ? '<div style="color:var(--danger-ink,var(--danger));font-weight:700">⚠ 好看的陷阱警示：纯量价形态优秀，但触发 v6 硬排雷红灯，严防高位出货/恶庄！</div>' : '';
      extHtml = `<div class="pc-ext-box${isTrap ? ' is-trap' : ''}"><div class="pc-mut">外置参考（阶段二 · 不影响纯量价匹配度）</div><div>${v6Txt}${mlTxt}${v7Txt}</div>${badTxt}${trapWarn}</div>`;
    }
    return `<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
        <div><strong style="font-size:15px;cursor:pointer" data-open-kline="${esc(row.ts_code || row.code6)}" data-open-name="${esc(row.name)}">${esc(row.name)} (${esc(row.code6)})</strong>
        <div class="pc-mut" style="font-size:11px">${esc(strat)} 尺子 · ${esc(ru.sub_prototype || '')}</div></div>${fmtMatchStamp(scVal)}
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px">
        <span class="pc-badge mut">较昨量 ${Number(row.r_vol_1d || 1).toFixed(2)}x</span>
        <span class="pc-badge mut">KDJ-J ${Number(row.kdj_j || 0).toFixed(1)}</span>
        <span class="pc-badge mut">砖 ${Number(row.brick || 0).toFixed(1)}</span>
      </div>
      <div style="display:flex;gap:5px;flex-wrap:wrap;margin-bottom:6px">${(row.resonance_tags || []).map((t) => `<span class="pc-badge res">${esc(t)}</span>`).join(' ')} ${(row.dirty_flags || []).map((d) => `<span class="pc-badge dirty">${esc(d)}</span>`).join(' ')}</div>
      ${chainParts.length ? `<div style="margin:6px 0;font-size:12px;color:var(--accent-ink,var(--accent))">${esc(chainParts.join(' ｜ '))}</div>` : ''}
      <div style="margin-top:10px;font-weight:600;font-size:12px">五维纯量价美学拆解</div>${dimHtml}
      <div style="margin-top:12px;font-weight:600;font-size:12px">Top-3 历史手工完美图孪生对照</div>${twins}${extHtml}`;
  }

  function render() {
    if (unmounted || !bodyEl) return;
    const m = state.meta || {};
    const q = state.query.trim().toLowerCase();
    const list = state.rows.filter((r) => {
      if (q && !(String(r.code6).includes(q) || String(r.name || '').toLowerCase().includes(q))) return false;
      if (state.hints) {
        const v6 = v6InfoOf(r.code6);
        if (state.excludeV6Bad && v6?.hasBad) return false;
        if (state.mainlineSAOnly && v6?.mg !== 'S' && v6?.mg !== 'A') return false;
      }
      return true;
    });
    state.selected = list.find((x) => x.code6 === state.selected?.code6) || list[0] || null;
    const scMap = m.strategy_counts || {};
    const tabsHtml = TABS.map(([id, label]) => {
      const cnt = id === 'RESONANCE' ? (m.resonance_candidates || 0) : ((scMap[id]?.S || 0) + (scMap[id]?.A || 0));
      return `<button class="pc-tab ${state.tab === id ? 'active' : ''}" data-tab="${id}">${esc(label)} (${cnt})</button>`;
    }).join('');
    const rowsHtml = list.map((r) => {
      const sc = r._view_score ?? r.best_score;
      const proto = r._view_proto || r.rulers?.[r.best_strategy]?.sub_prototype || '';
      const pct = Number(r.pct_chg);
      const chain = r.confirmed_b1_date ? `B1@${r.confirmed_b1_date}` : (r.anchor_b2_date ? `B2@${r.anchor_b2_date}` : '-');
      const v6 = v6InfoOf(r.code6);
      const v6Cell = v6?.score != null
        ? `<span class="pc-v6-cell"><strong>${v6.score.toFixed(1)}</strong><span class="pc-mut">${esc(v6.grade)}</span>${(v6.mg === 'S' || v6.mg === 'A') ? `<span class="pc-badge ml">${esc(v6.mg)}主线</span>` : ''}${v6.bads.length ? `<span class="pc-badge dirty">${esc(v6.bads[0])}</span>` : ''}</span>`
        : '<span class="pc-mut">—</span>';
      return `<tr class="${state.selected?.code6 === r.code6 ? 'sel' : ''}" data-row-code="${esc(r.code6)}" data-ctx="stock" data-code="${esc(r.ts_code || r.code6)}" data-name="${esc(r.name)}">
        <td data-open-kline="${esc(r.ts_code || r.code6)}" data-open-name="${esc(r.name)}"><strong>${esc(r.name)}</strong> <span class="pc-mut">${esc(r.code6)}</span></td>
        <td>${fmtMatchStamp(sc)}</td><td>${v6Cell}</td>
        <td class="${pct >= 0 ? 'pc-up' : 'pc-dn'}">${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%</td>
        <td><strong>${Number(r.r_vol_1d || 1).toFixed(2)}x</strong></td>
        <td>${esc(proto)}</td><td>${esc((r.resonance_tags || []).join(' / ') || '-')}</td><td class="pc-mut">${esc(chain)}</td></tr>`;
    }).join('');

    if (metaEl) {
      metaEl.innerHTML = `<span>交易日: <strong>${esc(m.asof)}</strong></span><span>覆盖: ${esc(m.universe_scored)} 只</span>`
        + `<span>口径: <strong>纯量价 · 较昨量 V[t]/V[t-1]</strong></span><span>模型: ${esc(m.version)} (${esc(m.trained_on_gpu)})</span>`
        + `<button type="button" class="pc-refresh-btn" data-pc-refresh="1"${state.refreshing ? ' disabled' : ''} title="基于本地 K 线库重新推理全市场完美图">${state.refreshing ? '计算中…' : '↻ 重新计算'}</button>`;
    }
    const h = !!state.hints;
    bodyEl.innerHTML = `${buildTrafficLight(state.panic, state.regime, state.breadth)}
      <div class="pc-tabs">${tabsHtml}</div>
      <div class="pc-ctrl">
        <label>最低匹配度: <input id="pc-min-score" type="range" min="40" max="90" step="5" value="${state.minScore}" /> <strong>${state.minScore}%</strong></label>
        <label><input id="pc-no-dirty" type="checkbox" ${state.excludeDirty ? 'checked' : ''} /> 排除脏图/出货瑕疵</label>
        ${h ? `<label><input id="pc-no-v6bad" type="checkbox" ${state.excludeV6Bad ? 'checked' : ''} /> 排除 v6 硬排雷红灯</label><label><input id="pc-ml-sa" type="checkbox" ${state.mainlineSAOnly ? 'checked' : ''} /> 仅看 S/A 主线板块</label>` : ''}
        <input id="pc-search" type="text" placeholder="代码/名称筛选..." value="${esc(state.query)}" />
        <span class="pc-mut">命中 ${list.length} 只（点击股票名直开 K 线）</span>
      </div>
      <div class="pc-grid">
        <div class="pc-tbl-wrap">${list.length ? `<table class="pc-tbl"><thead><tr><th>标的</th><th>形态匹配度</th><th>v6综合 / 排雷</th><th>涨跌幅</th><th>较昨量比</th><th>命中定式</th><th>共振</th><th>B1/B2锚点</th></tr></thead><tbody>${rowsHtml}</tbody></table>` : '<div class="pc-empty">当前策略尺子与筛选条件下无命中标的</div>'}</div>
        <div class="pc-detail">${renderDetail(state.selected)}</div>
      </div>`;

    bindRefresh();
    bodyEl.querySelectorAll('.pc-tab').forEach((b) => b.addEventListener('click', () => { state.tab = b.getAttribute('data-tab'); loadRows(); }));
    const on = (sel, ev, fn) => bodyEl.querySelector(sel)?.addEventListener(ev, fn);
    on('#pc-min-score', 'change', (e) => { state.minScore = Number(e.target.value); loadRows(); });
    on('#pc-no-dirty', 'change', (e) => { state.excludeDirty = !!e.target.checked; loadRows(); });
    on('#pc-no-v6bad', 'change', (e) => { state.excludeV6Bad = !!e.target.checked; render(); });
    on('#pc-ml-sa', 'change', (e) => { state.mainlineSAOnly = !!e.target.checked; render(); });
    on('#pc-search', 'input', (e) => { state.query = e.target.value; render(); });
    bodyEl.querySelectorAll('tr[data-row-code]').forEach((tr) => tr.addEventListener('click', () => {
      const found = list.find((x) => x.code6 === tr.getAttribute('data-row-code'));
      if (found) { state.selected = found; render(); }
    }));
  }

  loadAll();
  return { unmount() { unmounted = true; clearTimeout(loadTimer); stopPoll(); container.innerHTML = ''; } };
}

export default { cards: [{ id: 'perfect_chart.main', mount: mountCard }] };
