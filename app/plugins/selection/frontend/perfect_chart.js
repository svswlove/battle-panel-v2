// 选股卡 · 纯量价完美图稀缺印章、同战法尺子匹配与「完美图海选」模式控制器
import { esc, num as _toNum, errText, normalizeStockCode } from '/web/shared/format.js';

const isNum = (v) => _toNum(v) !== null;
const PC_STRAT_MAP = { B1: 'B1', B2: 'B2', B3: 'B3', BRICK: 'BRICK', NEEDLE: 'NEEDLE', '砖形图': 'BRICK', '单针': 'NEEDLE' };
const PC_STRAT_IDX = { B1: 3, B2: 4, B3: 5, BRICK: 6, NEEDLE: 7 };
const PC_POLL_MS = 1200, PC_POLL_TIMEOUT_MS = 90000;
const ML_INFO = { S: { lb: 'S主线', k: 'accel', c: false }, A: { lb: 'A主线', k: 'pullback', c: false }, B: { lb: 'B观察', k: 'watch', c: false }, C: { lb: '走坏', k: 'broken', c: true } };

export const PC_TABS = [
  { key: 'B1', label: 'B1' }, { key: 'B2', label: 'B2' }, { key: 'B3', label: 'B3' },
  { key: 'BRICK', label: '砖形图' }, { key: 'NEEDLE', label: '单针' }, { key: 'RESONANCE', label: '共振精选' },
];
export const PC_MIN_PRESETS = [70, 75, 80, 85];
const isReplayNow = () => { try { return !!(typeof window !== 'undefined' && window.__v2SimShell && typeof window.__v2SimShell.isReplay === 'function' && window.__v2SimShell.isReplay()); } catch (e) { return false; } };

export const readPerfectChart = (j) => (j && !j.__error && j.ok && j.map)
  ? { state: 'ok', map: j.map, asof: j.asof || '', protos: (j.protos && typeof j.protos === 'object') ? j.protos : {}, res: (j.res && typeof j.res === 'object') ? j.res : {} }
  : { state: 'none', map: {}, protos: {}, res: {}, asof: '' };

export function pcHitForRow(r, S) {
  if (!r) return null;
  if (r._pcHit && typeof r._pcHit === 'object') return r._pcHit;
  if (!S || !S.pc || S.pc.state !== 'ok') return null;
  const c6 = r.code6 || String(r.code || '').split('.')[0], arr = S.pc.map[c6];
  if (!Array.isArray(arr)) return null;
  const gRaw = String(S.group || ''), gKey = gRaw.startsWith('pc:') ? gRaw.slice(3) : gRaw;
  const grpSk = PC_STRAT_MAP[gKey] || '', prim = (!grpSk && Array.isArray(r.zg_strats) && r.zg_strats.length) ? (PC_STRAT_MAP[r.zg_strats[0]] || '') : '';
  const strat = grpSk || (prim && PC_STRAT_IDX[prim] != null ? prim : String(arr[0] || ''));
  const score = Number(grpSk ? arr[PC_STRAT_IDX[grpSk]] : (prim && PC_STRAT_IDX[prim] != null ? arr[PC_STRAT_IDX[prim]] : arr[1]));
  if (!isFinite(score) || score <= 0) return null;
  return {
    strat, score, tier: score >= 85 ? 's' : (score >= 75 ? 'a' : ''),
    proto: (S.pc.protos[c6] && strat && S.pc.protos[c6][strat]) ? String(S.pc.protos[c6][strat]) : '',
    resTags: Array.isArray(S.pc.res[c6]) ? S.pc.res[c6] : [],
    rVol1d: arr[9] != null && isFinite(Number(arr[9])) ? Number(arr[9]) : null,
  };
}
export const pcScoreOf = (r, S) => (pcHitForRow(r, S) || {}).score ?? null;

export function pcStampHtml(r, S) {
  const h = pcHitForRow(r, S);
  if (!h || (!h.tier && !h.showScore)) return '';
  const tier = h.tier || 'n';
  const parts = [`纯量价完美图（${h.strat || '最佳'}尺子 · 形态匹配度 ${h.score.toFixed(1)}%`, h.proto, h.rVol1d != null && `较昨量 ${h.rVol1d.toFixed(2)}x`, h.resTags && h.resTags.length && h.resTags.join('/')].filter(Boolean);
  const txt = h.showScore
    ? (tier === 's' ? `✦ 完美图 ${h.score.toFixed(1)}%` : (tier === 'a' ? `◇ 准完美 ${h.score.toFixed(1)}%` : `匹配 ${h.score.toFixed(1)}%`))
    : (tier === 's' ? '✦ 完美图' : '◇ 准完美');
  return `<span class="sel-pc is-${tier}" title="${esc(`${parts.join(' · ')}）`)}">${txt}</span>`;
}

export function v6TrapInfo(r, S) {
  const h = pcHitForRow(r, S);
  if (!h || !(Number(h.score) >= 75)) return null;
  const c6 = (r && (r.code6 || String(r.code || '').split('.')[0])) || '';
  const hm = (S && S.hints && S.hints.state === 'ok' && S.hints.map) ? S.hints.map[c6] : null;
  const reasons = [];
  let hasRed = false;
  if (hm) {
    const alerts = Array.isArray(hm[2]) ? hm[2] : [];
    for (const a of alerts) { if (a && a[0] === 'bad' && a[1]) reasons.push(String(a[1])); }
    if (reasons.length > 0 || Number(hm[0]) === 0 || String(hm[9] || '') === 'red') hasRed = true;
  }
  if (r && (r._dp === 'O' || r._dp === 'X')) {
    hasRed = true;
    if (!reasons.length) reasons.push(r._dp === 'O' ? '过热封顶' : '出货风控');
  }
  const vetoes = ((r && r.score && r.score.veto_reason) || []).filter((x) => /^(V1|V2)/.test(String(x)));
  if (vetoes.length) {
    hasRed = true;
    for (const v of vetoes) if (!reasons.includes(String(v))) reasons.push(String(v));
  }
  if (!hasRed) return null;
  return { score: Number(h.score), reasons: reasons.length ? reasons : ['v6硬排雷红灯'] };
}
export const isPcTrap = (r, S) => !!v6TrapInfo(r, S);

export function buildPcTrafficLight(traffic, meta, refreshing, replay) {
  const t = traffic || {}, panicDoc = t.panic, regimeDoc = t.regime, breadthDoc = t.breadth;
  const panicRaw = panicDoc && (panicDoc.panic ?? panicDoc.score ?? (panicDoc.latest && panicDoc.latest.panic));
  const panicVal = panicRaw != null && isFinite(Number(panicRaw)) ? Number(panicRaw) : null;
  const panicState = (panicDoc && (panicDoc.state || (panicDoc.latest && panicDoc.latest.state))) || '';
  const regState = (regimeDoc && regimeDoc.state) || '';
  const bRatio = (breadthDoc && breadthDoc.market && breadthDoc.market.ratio != null) ? Number(breadthDoc.market.ratio) : null;
  let cls = '', light = '择时数据暂缺', desc = '阶段一纯量价形态匹配不受影响';
  if (panicVal != null) {
    if (panicVal >= 70) {
      cls = regState === '多' ? 'is-green' : 'is-yellow';
      light = regState === '多' ? '绿灯 · 顺风窗口' : '黄灯 · 广度脉冲';
      desc = regState === '多' ? '广度温度计 ≥70 且全A AMV 多头（顺风区）' : '广度 ≥70 但全A AMV 未翻多，精选主线控仓';
    } else if (panicVal < 40) {
      cls = 'is-red'; light = '红灯 · 冰点逆风'; desc = '广度温度计 <40（逆风区，谨防盲目抄飞刀）';
    } else {
      cls = 'is-yellow'; light = '黄灯 · 中性震荡'; desc = '40 ≤ 广度 < 70，优选 S/A 主线并避开 v6 硬排雷红灯';
    }
  } else if (regState) {
    cls = regState === '多' ? 'is-green' : 'is-yellow';
    light = regState === '多' ? '绿灯 · AMV多头' : '黄灯 · AMV空头防御';
    desc = '广度温度计未就绪，按全A AMV体制参考';
  }
  const metrics = [
    panicVal != null ? `广度 <b>${panicVal.toFixed(1)}</b>${panicState ? ` (${esc(panicState)})` : ''}` : '',
    regState ? `全A AMV <b>${esc(regState)}</b>` : '',
    (bRatio != null && isFinite(bRatio)) ? `AMV≥MA10 <b>${(bRatio * 100).toFixed(1)}%</b>` : '',
  ].filter(Boolean);
  const avail = !!(meta && meta.available), dis = (refreshing || replay) ? ' disabled' : '';
  const btnTip = replay ? '回放态禁跑完美图重算（仅实盘可用）' : '基于本地 K 线库重新推理全市场完美图快照（约 4–5 秒）';
  const btnTxt = refreshing ? '计算中…' : (avail ? '↻ 重新计算' : '✦ 立即生成完美图');
  const html = `<div class="sel-pc-ban-l"><span class="sel-pc-light">${esc(light)}</span><span>${esc(desc)}</span>${metrics.length ? `<span class="sel-pc-note">｜ ${metrics.join(' · ')}</span>` : ''}</div>`
    + `<div class="sel-pc-ban-r"><span class="sel-pc-note">阶段二外置择时参考</span><button type="button" class="sel-mini${avail ? '' : ' on'}" data-act="pc-refresh"${dis} title="${esc(btnTip)}">${esc(btnTxt)}</button></div>`;
  return { cls, html };
}

function indexSelectionRows(data) {
  const byCode6 = Object.create(null);
  if (!data || !Array.isArray(data.groups)) return byCode6;
  const collect = (rows) => {
    for (const r of (rows || [])) {
      const c6 = r && (r.code6 || String(r.code || '').split('.')[0]);
      if (c6 && !byCode6[c6]) byCode6[c6] = r;
    }
  };
  for (const g of data.groups) collect(g && g.rows);
  collect((data.leader_pullback_watch || {}).rows);
  return byCode6;
}

export function mapPcRowsToSelection(rawRows, S) {
  const baseByC6 = indexSelectionRows(S.data), bmAll = (S.data && S.data.board_map) || {};
  const scOk = S.score && S.score.state === 'ok', scMap = (scOk && S.score.map) || {}, scTags = (scOk && S.score.tags) || {};
  const hmOk = S.hints && S.hints.state === 'ok', hmMap = (hmOk && S.hints.map) || {}, mlMap = (hmOk && S.hints.mlGrades) || {};
  const out = [];
  for (const raw of (rawRows || [])) {
    const c6 = String((raw && raw.code6) || '').trim();
    if (!c6) continue;
    const base = baseByC6[c6] || null, bm = bmAll[c6] || {}, scHit = scMap[c6] || null, hHit = hmMap[c6] || null;
    const strat = String(raw._view_strategy || (S.pcTab !== 'RESONANCE' ? S.pcTab : '') || raw.best_strategy || '');
    const ru = (raw.rulers && raw.rulers[strat]) || {};
    const matchScore = Number(raw._view_score ?? ru.score ?? raw.best_score ?? 0);
    const proto = String(raw._view_proto || ru.sub_prototype || raw.brick_sub_style || '').trim();
    const resTags = Array.isArray(raw.resonance_tags) ? raw.resonance_tags.filter(Boolean).map(String) : [];
    const dirtyFlags = Array.isArray(raw.dirty_flags) ? raw.dirty_flags.filter(Boolean).map(String) : [];
    const rVol1d = isNum(raw.r_vol_1d) ? Number(raw.r_vol_1d) : null;
    const badges = [];
    if (proto) badges.push({ label: proto, cls: 'q', desc: `${strat || '完美图'}命中定式：${proto}` });
    else if (strat) badges.push({ label: strat, cls: 'q', desc: `完美图尺子：${strat}` });
    for (const rt of resTags) badges.push({ label: rt, cls: 'y', desc: `多策略共振：${rt}` });
    if (raw.confirmed_b1_date) badges.push({ label: `B1@${String(raw.confirmed_b1_date).slice(5)}`, cls: 'w', desc: `回溯确认 B1：${raw.confirmed_b1_date}` });
    else if (raw.anchor_b2_date) badges.push({ label: `B2@${String(raw.anchor_b2_date).slice(5)}`, cls: 'w', desc: `前序锚点 B2：${raw.anchor_b2_date}` });
    for (const df of dirtyFlags) badges.push({ label: df, cls: 'r', desc: `形态瑕疵：${df}` });
    const mg = (!base || !base.mainline) ? String(mlMap[c6] || '').toUpperCase() : '';
    const mlFallback = (mg && ML_INFO[mg]) ? { g: mg, lb: ML_INFO[mg].lb, k: ML_INFO[mg].k, c: ML_INFO[mg].c } : null;
    const closeVal = isNum(raw.close) ? Number(raw.close) : (base && isNum(base.close) ? Number(base.close) : null);
    out.push({
      code: String(raw.ts_code || (base && base.code) || normalizeStockCode(c6)),
      code6: c6,
      name: String(raw.name || (base && base.name) || c6),
      group: S.pcTab || 'B1',
      badges,
      close: closeVal,
      price: closeVal,
      curr_price: closeVal,
      entry_date: String((S.pcMeta && S.pcMeta.asof) || (base && base.entry_date) || ((S.data && S.data.date) || '')),
      entry_price: closeVal,
      since_pct: (closeVal != null && closeVal > 0) ? 0 : null,
      pct: isNum(raw.pct_chg) ? Number(raw.pct_chg) : (base && isNum(base.pct) ? Number(base.pct) : null),
      pct_5m: (base && isNum(base.pct_5m)) ? Number(base.pct_5m) : null,
      vol_ratio: rVol1d != null ? rVol1d : (base && isNum(base.vol_ratio) ? Number(base.vol_ratio) : null),
      j: isNum(raw.kdj_j) ? Number(raw.kdj_j) : (base && isNum(base.j) ? Number(base.j) : null),
      mcap_yi: isNum(raw.mcap_yi) ? Number(raw.mcap_yi) : (base && isNum(base.mcap_yi) ? Number(base.mcap_yi) : null),
      flow_yi: (base && isNum(base.flow_yi)) ? Number(base.flow_yi) : null,
      sector: (base && base.sector) || ((bm.ind && bm.ind[0]) ? { name: bm.ind[0], code: (bm.ind_codes && bm.ind_codes[0]) || '' } : null),
      concept: (base && base.concept) || ((bm.con && bm.con[0]) ? { n: bm.con[0], src: 'hot' } : null),
      true_cluster: (base && base.true_cluster) || null,
      mainline: (base && base.mainline) || mlFallback,
      role: (base && base.role) || null,
      spark: (base && base.spark) || null,
      defense: (base && base.defense) || null,
      rs_u40_20d: base ? base.rs_u40_20d : null,
      rs_u40_ok: base ? base.rs_u40_ok : undefined,
      score: (base && base.score) || null,
      _ds: (scHit && scHit[0] != null) ? Number(scHit[0]) : (hHit && hHit[5] != null ? Number(hHit[5]) : null),
      _dg: (scHit && scHit[1]) || (hHit && hHit[6] ? String(hHit[6]) : null),
      _dp: scTags[c6] || '',
      _pcHit: {
        strat, score: matchScore, tier: matchScore >= 85 ? 's' : (matchScore >= 75 ? 'a' : ''),
        proto, resTags, rVol1d, showScore: true,
      },
    });
  }
  return out;
}

export function createPcController({
  S, api, setStatus, showToast, dispatchToast, tb, pr, syncActiveGroup, ensureStratScore, computeView, paintRowsAndEmpty,
}) {
  let pollTimer = null, loadSeq = 0;
  const isPc = () => S.mode === 'pc';
  const stopPoll = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
  const toastBoth = (txt, kind = 'info') => { showToast(txt); if (dispatchToast) dispatchToast(txt, kind); };

  const paintPcBanner = () => {
    const el = S.el.pcBanner;
    if (!el) return;
    if (!isPc()) { el.hidden = true; return; }
    el.hidden = false;
    const { cls, html } = buildPcTrafficLight(S.pcTraffic, S.pcMeta, S.pcRefreshing, isReplayNow());
    const fullCls = `sel-pc-banner${cls ? ` ${cls}` : ''}`;
    if (el.className !== fullCls) el.className = fullCls;
    if (S.html.pcBanner !== html) { S.html.pcBanner = html; el.innerHTML = html; }
  };

  const paintPcTabs = () => {
    const m = S.pcMeta || {}, scMap = m.strategy_counts || {}, cur = S.pcTab || 'B1';
    const html = PC_TABS.map((t) => {
      const sc = scMap[t.key] || {};
      const cnt = t.key === 'RESONANCE' ? (m.resonance_candidates || 0) : ((sc.S || 0) + (sc.A || 0));
      const tip = t.key === 'RESONANCE'
        ? `多策略共振候选 ${cnt} 只`
        : `${t.label} · S级完美 ${sc.S || 0} + A级准完美 ${sc.A || 0}${sc.active != null ? `（激活候选 ${sc.active}）` : ''}`;
      return `<button type="button" class="sel-tab${t.key === cur ? ' on' : ''}" data-pc-tab="${esc(t.key)}" title="${esc(tip)}">${esc(t.label)}<span class="n">${cnt}</span></button>`;
    }).join('');
    if (S.html.pcTabs !== html) { S.html.pcTabs = html; S.el.tabs.innerHTML = html; }
  };

  const paintPcCtrl = () => {
    const box = S.el.pcCtrl;
    if (!box) return;
    if (!isPc()) { box.hidden = true; return; }
    box.hidden = false;
    const minVal = isFinite(Number(S.pcMinScore)) ? Number(S.pcMinScore) : 70, noDirty = S.pcExcludeDirty !== false;
    const inp = box.querySelector('[data-pc-min]');
    if (!inp) {
      box.innerHTML = `<div class="sel-seg" data-pv-glide="pill" role="group" aria-label="完美图最低匹配度"><span class="sel-seg-lbl">匹配度</span>`
        + PC_MIN_PRESETS.map((v) => `<button type="button" class="sel-seg-btn${Math.abs(minVal - v) < 1e-9 ? ' on' : ''}" data-pc-min-preset="${v}">≥${v}%</button>`).join('')
        + `</div><span class="sel-pc-inp-wrap"><input type="number" class="sel-inp" min="40" max="95" step="5" data-pc-min value="${esc(String(minVal))}" aria-label="最低匹配度百分比" title="最低形态匹配度阈值（40%–95%）"><span class="sel-sub">%</span></span>`
        + `<button type="button" class="sel-pill-tog${noDirty ? ' on' : ''}" data-pc-toggle="nodirty" aria-pressed="${noDirty ? 'true' : 'false'}" title="排除含高位放量长阴/长上影等出货瑕疵的脏图"><span class="sel-dot"></span>排除脏图</button>`;
      return;
    }
    const activeEl = typeof document !== 'undefined' ? document.activeElement : null;
    box.querySelectorAll('[data-pc-min-preset]').forEach((b) => {
      const pv = parseFloat(b.getAttribute('data-pc-min-preset'));
      b.classList.toggle('on', isFinite(pv) && Math.abs(minVal - pv) < 1e-9);
    });
    if (activeEl !== inp && inp.value !== String(minVal)) inp.value = String(minVal);
    const dirtyBtn = box.querySelector('[data-pc-toggle="nodirty"]');
    if (dirtyBtn) { dirtyBtn.classList.toggle('on', noDirty); dirtyBtn.setAttribute('aria-pressed', String(noDirty)); }
  };

  const remountPcRows = () => { S.pcMappedRows = mapPcRowsToSelection(S.pcRows || [], S); };

  const renderAllPc = () => {
    S.group = `pc:${S.pcTab || 'B1'}`;
    syncActiveGroup(); ensureStratScore(S.group);
    if (S.el.regime) { S.el.regime.hidden = true; S.el.regime.textContent = ''; S.html.regime = ''; }
    if (S.el.btnRegime) S.el.btnRegime.hidden = true;
    if (S.el.note) { S.el.note.hidden = true; S.el.note.textContent = ''; }
    tb.paintTop(); paintPcBanner(); paintPcTabs(); paintPcCtrl(); tb.paintFilterBar(); pr.paintPanels();
    computeView(); tb.paintSortBar(); tb.paintHead(); tb.paintStat(); S.html.range = null; paintRowsAndEmpty();
  };

  const repaintPc = (keepPanel) => {
    S.group = `pc:${S.pcTab || 'B1'}`;
    syncActiveGroup(); ensureStratScore(S.group);
    paintPcBanner(); paintPcTabs(); paintPcCtrl(); tb.paintFilterBar();
    if (!keepPanel) { S.html.panels = null; pr.paintPanels(); }
    computeView(); tb.paintSortBar(); tb.paintStat(); S.html.range = null; paintRowsAndEmpty();
  };

  const loadPcRows = async (silent) => {
    if (!S.alive) return;
    if (!S.pcMeta || !S.pcMeta.available) {
      S.pcRows = []; S.pcMappedRows = [];
      if (isPc()) renderAllPc();
      return;
    }
    const mySeq = ++loadSeq;
    const qs = new URLSearchParams({
      strategy: S.pcTab || 'B1',
      min_score: String(isFinite(Number(S.pcMinScore)) ? Number(S.pcMinScore) : 70),
      exclude_dirty: S.pcExcludeDirty !== false ? '1' : '0',
      limit: '500',
    }).toString();
    const res = await api.get('/api/p/perfect_chart/rows?' + qs).catch((e) => ({ __error: errText(e) }));
    if (!S.alive || mySeq !== loadSeq) return;
    S.pcRows = (res && !res.__error && Array.isArray(res.rows)) ? res.rows : [];
    remountPcRows();
    if (isPc()) {
      if (!silent && S.el.vp) S.el.vp.scrollTop = 0;
      renderAllPc();
    }
  };

  const loadPc = async (force, silent) => {
    if (!S.alive || S.pcLoading || (S.pcMeta && !force)) return;
    S.pcLoading = true;
    const savedScroll = silent && S.el.vp ? S.el.vp.scrollTop : 0;
    if (!silent && isPc()) {
      S.el.rows.innerHTML = '<div class="sel-hint">正在加载纯量价完美图海选快照…</div>';
      S.html.rowsH = 'auto'; S.el.rows.style.height = 'auto';
    }
    try {
      const [meta, panic, regime, breadth] = await Promise.all([
        api.get('/api/p/perfect_chart/meta').catch((e) => ({ available: false, reason: errText(e) })),
        api.get('/api/panic').catch(() => null),
        api.get('/api/p/amv/regime').catch(() => null),
        api.get('/api/p/amv/breadth').catch(() => null),
      ]);
      if (!S.alive) return;
      S.pcMeta = (meta && typeof meta === 'object') ? meta : { available: false, reason: '完美图元数据未就绪' };
      S.pcTraffic = { panic, regime, breadth };
      S.html.pcBanner = S.html.pcTabs = null;
      await loadPcRows(silent);
      if (silent && isPc() && S.el.vp) S.el.vp.scrollTop = savedScroll;
    } finally { S.pcLoading = false; }
  };

  const triggerPcRefresh = async () => {
    if (!S.alive || S.pcRefreshing) return;
    if (isReplayNow()) {
      toastBoth('回放态禁跑完美图重算', 'warn');
      paintPcBanner();
      return;
    }
    const scriptKey = (S.pcMeta && S.pcMeta.refresh_script) || 'perfect_chart_refresh';
    const baseMtime = (S.pcMeta && S.pcMeta.mtime) || 0, wasAvail = !!(S.pcMeta && S.pcMeta.available);
    S.pcRefreshing = true; S.html.pcBanner = S.html.empty = null;
    if (isPc()) renderAllPc();
    const res = await api.post('/api/shell/run-script', { name: scriptKey }).catch((e) => ({ __error: errText(e) }));
    if (!S.alive) { S.pcRefreshing = false; return; }
    if (!res || res.__error || (res.ok === false && res.reason !== 'busy')) {
      S.pcRefreshing = false; S.html.pcBanner = S.html.empty = null;
      const msg = (res && (res.__error || res.detail || res.message)) || '请求失败';
      setStatus(`完美图生成未启动：${msg}`, 'err'); toastBoth(`完美图生成未启动：${msg}`, 'err');
      if (isPc()) renderAllPc();
      return;
    }
    const startMsg = res.reason === 'busy' ? '完美图正在后台计算中，请稍候…' : '已启动本地完美图推理（约 4–5 秒），算完自动刷新…';
    setStatus(startMsg, 'ok'); toastBoth(startMsg, 'info');
    stopPoll();
    const startedAt = Date.now();
    pollTimer = setInterval(async () => {
      if (!S.alive) return stopPoll();
      const m = await api.get('/api/p/perfect_chart/meta').catch(() => null);
      if (!S.alive) return stopPoll();
      if (m && m.available && (!wasAvail || Number(m.mtime || 0) > Number(baseMtime || 0))) {
        stopPoll(); S.pcRefreshing = false; S.pcMeta = m; S.html.pcBanner = S.html.pcTabs = S.html.empty = null;
        const pcMap = await api.get('/api/p/perfect_chart/map').catch(() => null);
        if (!S.alive) return;
        if (pcMap) S.pc = readPerfectChart(pcMap);
        setStatus(`完美图快照已更新（${m.asof || '—'} · 覆盖 ${m.universe_scored || 0} 只）`, 'ok');
        toastBoth(`完美图快照已更新（${m.asof || '—'}）`, 'success');
        await loadPcRows(false);
        return;
      }
      if (Date.now() - startedAt > PC_POLL_TIMEOUT_MS) {
        stopPoll(); S.pcRefreshing = false; S.html.pcBanner = S.html.empty = null;
        setStatus('完美图计算耗时较长，请稍后点击刷新查看', 'err');
        if (isPc()) renderAllPc();
      }
    }, PC_POLL_MS);
  };

  const handlePcClick = (t) => {
    if (!t || !t.closest) return false;
    if (t.closest('[data-act="pc-refresh"]')) { triggerPcRefresh(); return true; }
    if (!isPc()) return false;
    const tabBtn = t.closest('[data-pc-tab]');
    if (tabBtn) {
      const k = tabBtn.getAttribute('data-pc-tab');
      if (k && k !== S.pcTab) {
        Object.assign(S, { pcTab: k, group: `pc:${k}`, panel: '', sortOpen: false, html: Object.create(null) });
        syncActiveGroup(); loadPcRows(false);
      }
      return true;
    }
    const mp = t.closest('[data-pc-min-preset]');
    if (mp) {
      const v = parseFloat(mp.getAttribute('data-pc-min-preset'));
      if (isFinite(v) && v !== S.pcMinScore) { S.pcMinScore = v; paintPcCtrl(); loadPcRows(false); }
      return true;
    }
    const tog = t.closest('[data-pc-toggle]');
    if (tog && tog.getAttribute('data-pc-toggle') === 'nodirty') {
      S.pcExcludeDirty = !(S.pcExcludeDirty !== false);
      paintPcCtrl(); loadPcRows(false);
      return true;
    }
    return false;
  };

  const handlePcInput = (t, isChange) => {
    if (!isPc() || !t || !t.hasAttribute || !t.hasAttribute('data-pc-min')) return false;
    if (!isChange) return true;
    const v = Math.max(0, Math.min(100, parseFloat(t.value)));
    if (isFinite(v) && v !== S.pcMinScore) { S.pcMinScore = v; paintPcCtrl(); loadPcRows(false); }
    return true;
  };

  const destroy = () => { stopPoll(); S.pcRefreshing = false; };
  S.pcDestroy = destroy;
  S.resetPcControls = () => {
    const changed = S.pcMinScore !== 70 || S.pcExcludeDirty === false;
    S.pcMinScore = 70; S.pcExcludeDirty = true; paintPcCtrl();
    if (changed) loadPcRows(false);
  };
  S.clearPcFilter = (key) => {
    if (key === 'pcmin' && S.pcMinScore !== 70) { S.pcMinScore = 70; paintPcCtrl(); loadPcRows(false); return true; }
    if (key === 'pcdirty' && S.pcExcludeDirty === false) { S.pcExcludeDirty = true; paintPcCtrl(); loadPcRows(false); return true; }
    return false;
  };
  S.syncPcReplayState = () => { S.html.pcBanner = S.html.empty = null; if (isPc()) { paintPcBanner(); if (!S.view.length) paintRowsAndEmpty(); } };

  return {
    isPc, remountPcRows, renderAllPc, repaintPc, loadPc, loadPcRows, triggerPcRefresh,
    handlePcClick, handlePcInput, paintPcBanner, paintPcTabs, paintPcCtrl, destroy,
  };
}
