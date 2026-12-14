// 大霄观测视图 ①（底部区间看板 + 沙盘）与 ②（指数相对位置 + 沙盘表）
import {
  EMO, CAP, EMO_OPTS, CAP_OPTS, FLOW_OPTS, SIM_EMO_OPTS,
  esc, escAttr, num, sgn, fmt2, clsNum, zoneOf, pillClsOf, oneLiner,
  tempOf, levelColor, parseInputNumber, thermoBarHtml, sigBadgeHtml,
} from './helpers.js';
import { drawMainTempChart } from './charts.js';

export function renderTab1(self) {
  const b = self._data.branch1;
  const [zone, act] = zoneOf(b.temp);
  const pCls = pillClsOf(b.temp);
  const dv = b.temp != null && b.temp_prev != null ? b.temp - b.temp_prev : null;
  const d20 = b.temp != null && b.temp_20d_ago != null ? b.temp - b.temp_20d_ago : null;
  const arrow = (v) => v == null ? '—' : (v > 0 ? '↑' : (v < 0 ? '↓' : '→'));
  const val = b.valuation || {};

  const factorsHtml = (b.factors || []).map((f) => {
    const c = levelColor(f.value), stale = f.key === 'val' && b.pe_stale;
    const staleTxt = stale ? '（PE 截至 ' + esc(b.pe_as_of || '—') + '）' : '';
    return '<div class="dx-fac" title="' + escAttr(f.hint + staleTxt) + '">'
      + '<div class="dx-fac-top"><span class="dx-fac-name">' + esc(f.name) + (stale ? ' <span class="dx-warn">滞后</span>' : '') + '</span><span class="dx-fac-w">权重 ' + esc(f.weight) + '%</span></div>'
      + '<div class="dx-fac-val-row"><span class="dx-fac-v" style="color:' + c + '">' + num(f.value, 1) + '</span><span class="dx-fac-contrib">贡献 ' + num(f.contrib, 1) + '</span></div>'
      + '<div class="dx-fac-track"><i class="dx-fac-fill" style="width:' + Math.max(0, Math.min(100, f.value || 0)) + '%;background:' + c + '"></i></div>'
      + '<div class="dx-fac-desc">' + esc(f.desc) + staleTxt + '</div></div>';
  }).join('');

  const b2Rows = (self._data.branch2 && self._data.branch2.rows) || [];
  const peCards = b2Rows.map((r) => {
    const [rz] = zoneOf(r.pe_pct), rCls = pillClsOf(r.pe_pct), c = levelColor(r.pe_pct);
    const pct = Math.max(0, Math.min(100, r.pe_pct == null ? 0 : r.pe_pct));
    const pPct = r.price_pct == null ? null : Math.max(0, Math.min(100, r.price_pct));
    return '<div class="dx-pe-card">'
      + '<div class="dx-pe-top"><span class="dx-pe-name">' + esc(r.name) + ' <small class="dx-muted">' + esc(r.code) + '</small></span><span class="dx-pe-win">' + esc(r.type || '宽基') + ' · ' + esc(r.pe_window_type || '2012起') + '</span></div>'
      + '<div class="dx-pe-val-row"><span class="dx-pe-val">' + (r.pe == null ? '—' : 'PE ' + num(r.pe, 2)) + '</span><span class="dx-pill ' + rCls + '">PE分位 ' + num(r.pe_pct, 1) + '%</span></div>'
      + '<div class="dx-pe-bar"><div class="dx-pe-fill" style="width:' + pct.toFixed(1) + '%;background:' + c + '"></div></div>'
      + '<div class="dx-pe-foot"><span>点位 <b>' + (r.close == null ? '—' : num(r.close, 2)) + '</b>' + (pPct == null ? '' : '（3年位置 ' + num(pPct, 0) + '%）') + '</span><span>' + esc(rz) + '</span></div></div>';
  }).join('');

  const simS = self._sim || {};
  const simT = tempOf(simS.pePct, (EMO[simS.accounts] + EMO[simS.margin] + EMO[simS.funds] + EMO[simS.turnover]) / 4, (CAP[simS.cap] + CAP[simS.hj] + CAP[simS.sb]) / 3);
  const [simZone] = zoneOf(simT);

  self._pane('1').innerHTML = ''
    + '<div class="dx-card"><div class="dx-card-hd">'
    + '  <div class="dx-card-title"><h2>市场位置温度</h2><span class="dx-pill accent">真实行情驱动</span><span class="dx-card-sub">' + esc(b.index_name || '沪深300') + ' 日线 + 5 个可复现因子加权</span></div>'
    + '  <div class="dx-card-meta">点位 <b>' + num(b.index_close, 2) + '</b> ｜ 数据日 <b>' + esc(b.as_of) + '</b>' + (b.pe_stale ? ' · PE 滞后至 ' + esc(b.pe_as_of) : '') + '</div></div>'
    + '  <div class="dx-mp-main"><div class="dx-mp-score">'
    + '    <div class="dx-mp-big"><b style="color:' + levelColor(b.temp) + '">' + num(b.temp, 1) + '</b><span>分 / 100</span></div>'
    + '    <div class="dx-mp-zone-row"><span class="dx-pill ' + pCls + '">' + esc(zone) + '</span><span class="dx-mp-act">' + esc(act) + '</span></div>'
    + '    <div class="dx-delta-list">'
    + '      <div class="dx-delta-item"><span>较前一日</span><b class="' + clsNum(dv) + '">' + arrow(dv) + ' ' + num(Math.abs(dv || 0), 1) + '</b></div>'
    + '      <div class="dx-delta-item"><span>近 20 交易日</span><b class="' + clsNum(d20) + '">' + arrow(d20) + ' ' + num(Math.abs(d20 || 0), 1) + '</b></div>'
    + '      <div class="dx-delta-item"><span>指数近 20 日</span><b class="' + clsNum(b.index_chg_20d) + '">' + sgn(b.index_chg_20d, 2) + '%</b></div></div></div>'
    + '    <div class="dx-mp-right">' + thermoBarHtml(b.temp, '当前位置 ' + num(b.temp, 1) + ' 分', false)
    + '      <div class="dx-callout"><span><b>策略结论：</b>' + esc(act) + ' —— ' + esc(oneLiner(b.temp)) + '。</span><span class="dx-muted">越冷越低估 · 越热越谨慎</span></div></div></div>'
    + '  <div class="dx-facs">' + factorsHtml + '</div>'
    + '  <div class="dx-chart-hd"><div class="dx-card-title"><b>市场位置温度 与 沪深300 走势对照</b>'
    + '    <div class="dx-chart-legend"><span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--accent)"></i>温度（左轴 0–100）</span>'
    + '    <span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--dim)"></i>沪深300（右轴）</span></div></div>'
    + '    <div class="dx-span-seg" data-spans="1">'
    + '      <button type="button" data-span="1"' + (self._spanYears === 1 ? ' class="on"' : '') + '>近1年</button>'
    + '      <button type="button" data-span="2"' + (self._spanYears === 2 ? ' class="on"' : '') + '>近2年</button>'
    + '      <button type="button" data-span="3"' + (self._spanYears === 3 ? ' class="on"' : '') + '>近3年</button></div></div>'
    + '  <div class="dx-chart" data-chart="1"></div>'
    + '  <details class="dx-details"><summary>算法口径与数据来源说明（点击展开）</summary><div class="dx-details-body">'
    + '    <div><b>PE 分位窗口差异：</b>中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。</div>'
    + '    <div>估值项：中证 index-perf 的 PE ' + num(val.pe, 2) + '，分位 ' + num(val.pct, 2) + '%（样本 ' + esc(val.n || 0) + ' 个交易日，自 ' + esc(val.first || '—') + '）。</div>'
    + (b.pe_stale ? '<div class="dx-warn">PE 实际数据日 ' + esc(b.pe_as_of || '—') + '，点位日 ' + esc(b.as_of || '—') + '（中证当日 PE 尚未发布）。</div>' : '')
    + '    <div>' + esc(b.method || '') + '。价格位置/均线/动量/成交额均来自东财沪深300 日线，不使用未来数据。</div></div></details></div>'
    + '<div class="dx-card"><details class="dx-sim-fold"><summary class="dx-sim-fold-sum"><div class="dx-sim-fold-left">'
    + '  <h2 style="margin:0;font-size:0.95rem">🧪 底部温度 · 极端情景沙盘推演</h2><span class="dx-pill accent">已按今日实盘自动预填</span>'
    + '  <span class="dx-pill ' + pillClsOf(simT) + '" data-sim-head="1">当前沪深300 推演 ' + num(simT, 1) + ' 分 · ' + esc(simZone) + '</span></div>'
    + '  <div class="dx-sim-fold-right"><span>仅作假定压力测试，日常无需手填 · 点击展开调整参数 ▾</span></div></summary>'
    + '  <div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button type="button" class="dx-btn mini" data-act="sim-reset">↺ 恢复今日自动实盘值</button></div>'
    + '  <div class="dx-sim-grid" data-sim-box="1"></div></details></div>'
    + '<div class="dx-card"><div class="dx-card-hd">'
    + '  <div class="dx-card-title"><h2>📈 指数相对位置速览</h2><span class="dx-card-sub">宽基 · 双创 · 风格 ' + b2Rows.length + ' 大指数实时估值与近3年点位位置</span></div>'
    + '  <div style="display:flex;align-items:center;gap:8px"><span class="dx-card-meta">数据日 <b>' + esc((self._data.branch2 && self._data.branch2.as_of) || '—') + '</b></span>'
    + '  <button type="button" class="dx-btn mini" data-go-tab="2">详情与温度判定 →</button></div></div>'
    + '  <div class="dx-pe-grid">' + peCards + '</div></div>';

  const pane1 = self._pane('1');
  const goT2 = pane1.querySelector('[data-go-tab="2"]');
  if (goT2) goT2.addEventListener('click', () => self._switchTab('2'));
  pane1.querySelector('[data-spans="1"]').addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-span]');
    if (!btn) return;
    self._spanYears = Number(btn.getAttribute('data-span')) || 3;
    pane1.querySelectorAll('[data-span]').forEach((x) => x.classList.toggle('on', Number(x.getAttribute('data-span')) === self._spanYears));
    drawMainTempChart(self._root && self._root.querySelector('[data-chart="1"]'), self._data.branch1, self._spanYears);
  });
  pane1.querySelector('[data-act="sim-reset"]').addEventListener('click', () => { self._resetSimState(); renderSim(self); });
  renderSim(self);
  drawMainTempChart(self._root && self._root.querySelector('[data-chart="1"]'), self._data.branch1, self._spanYears);
}

export function renderSim(self) {
  const box = self._pane('1') && self._pane('1').querySelector('[data-sim-box="1"]');
  if (!box || !self._sim) return;
  const s = self._sim;
  const selHtml = (field, opts, cur) => '<select class="dx-kv-inp" data-sim="' + field + '">'
    + opts.map((o) => '<option' + (o === cur ? ' selected' : '') + '>' + esc(o) + '</option>').join('') + '</select>';
  box.innerHTML = ''
    + '<div class="dx-kv-list">'
    + '  <div class="dx-kv"><label>沪深300 PE <small>参考</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="pe" value="' + fmt2(s.pe) + '"></div>'
    + '  <div class="dx-kv"><label>PE 历史分位 % <small>权重 50%</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="pePct" value="' + fmt2(s.pePct) + '"></div>'
    + '  <div class="dx-kv"><label>估值占 GDP % <small>巴菲特指标参考</small></label><input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="gdp" value="' + fmt2(s.gdp) + '"></div>'
    + '  <div class="dx-kv"><label>产业资本动向 <small>资金 1/3</small></label>' + selHtml('cap', CAP_OPTS, s.cap) + '</div>'
    + '  <div class="dx-kv"><label>汇金动向 <small>资金 1/3</small></label>' + selHtml('hj', FLOW_OPTS, s.hj) + '</div>'
    + '  <div class="dx-kv"><label>社保动向 <small>资金 1/3</small></label>' + selHtml('sb', FLOW_OPTS, s.sb) + '</div>'
    + '  <div class="dx-kv"><label>新开户数热度 <small>情绪 1/4</small></label>' + selHtml('accounts', SIM_EMO_OPTS, s.accounts) + '</div>'
    + '  <div class="dx-kv"><label>融资余额热度 <small>情绪 1/4</small></label>' + selHtml('margin', SIM_EMO_OPTS, s.margin) + '</div>'
    + '  <div class="dx-kv"><label>基金发行热度 <small>情绪 1/4</small></label>' + selHtml('funds', SIM_EMO_OPTS, s.funds) + '</div>'
    + '  <div class="dx-kv"><label>市场成交热度 <small>情绪 1/4</small></label>' + selHtml('turnover', SIM_EMO_OPTS, s.turnover) + '</div>'
    + '</div><div class="dx-sim-out" data-sim-out="1"></div>';
  box.addEventListener('input', (ev) => {
    const el = ev.target, k = el && el.getAttribute && el.getAttribute('data-sim');
    if (!k) return;
    self._sim[k] = (el.tagName === 'SELECT') ? el.value : parseInputNumber(el);
    paintSimOutput(self);
  });
  paintSimOutput(self);
}

function paintSimOutput(self) {
  const out = self._pane('1') && self._pane('1').querySelector('[data-sim-out="1"]');
  if (!out || !self._sim) return;
  const s = self._sim;
  const capTemp = Math.round(((CAP[s.cap] + CAP[s.hj] + CAP[s.sb]) / 3) * 10) / 10;
  const emoTemp = Math.round(((EMO[s.accounts] + EMO[s.margin] + EMO[s.funds] + EMO[s.turnover]) / 4) * 10) / 10;
  const valPct = s.pePct == null ? null : Math.max(0, Math.min(100, s.pePct));
  const total = tempOf(valPct, emoTemp, capTemp);
  const [zone, act] = zoneOf(total), pCls = pillClsOf(total);
  out.innerHTML = ''
    + '<div class="dx-sim-hero"><b style="color:' + levelColor(total) + '">' + (total == null ? '缺失' : num(total, 1)) + '</b><div class="lbl">情景测算 · 大霄温度（0 冷 ~ 100 热）</div></div>'
    + thermoBarHtml(total, '测算温度 ' + (total == null ? '—' : num(total, 1)), true)
    + '<div class="dx-sim-sub3">'
    + '  <div class="dx-sim-box"><span>估值分位(50%)</span><b>' + (valPct == null ? '—' : num(valPct, 1)) + '</b></div>'
    + '  <div class="dx-sim-box"><span>情绪温度(30%)</span><b>' + num(emoTemp, 1) + '</b></div>'
    + '  <div class="dx-sim-box"><span>资金温度(20%)</span><b>' + num(capTemp, 1) + '</b></div></div>'
    + '<div class="dx-callout"><span><span class="dx-pill ' + pCls + '">' + esc(zone) + '</span> <b>' + esc(act) + '</b></span><span class="dx-muted">' + esc(oneLiner(total)) + '</span></div>';
  const head = self._pane('1').querySelector('[data-sim-head="1"]');
  if (head) { head.className = 'dx-pill ' + pCls; head.textContent = '当前推演 ' + (total == null ? '缺失' : num(total, 1) + ' 分') + ' · ' + zone; }
}

function calcB2Row(tr, st) {
  const cap = (CAP[st.cap] + CAP[st.hj] + CAP[st.sb]) / 3;
  const t = tempOf(st.pct, EMO[st.emo], cap);
  const [zone, act] = zoneOf(t), pCls = pillClsOf(t);
  const barPct = t == null ? 0 : Math.max(0, Math.min(100, t));
  tr.querySelector('[data-out="temp"]').innerHTML = t == null
    ? '<span class="miss">缺失</span>'
    : '<span class="dx-mini-temp"><b style="color:' + levelColor(t) + '">' + num(t, 1) + '</b><span class="dx-mini-bar"><i style="width:' + barPct.toFixed(0) + '%;background:' + levelColor(t) + '"></i></span></span>';
  tr.querySelector('[data-out="zone"]').innerHTML = '<span class="dx-pill ' + pCls + '">' + esc(zone) + '</span>';
  tr.querySelector('[data-out="act"]').textContent = act;
  tr.querySelector('[data-out="one"]').textContent = oneLiner(t);
}

function paintB2Summary(self) {
  const box = self._pane('2') && self._pane('2').querySelector('[data-b2-sum="1"]');
  if (!box) return;
  const rows = (self._data.branch2 && self._data.branch2.rows) || [];
  let cDia = 0, cBaby = 0, cFair = 0, cTop = 0;
  const buyNames = [], sellNames = [], temps = [];
  for (let i = 0; i < rows.length; i++) {
    const st = self._b2[i];
    const t = tempOf(st.pct, EMO[st.emo], (CAP[st.cap] + CAP[st.hj] + CAP[st.sb]) / 3);
    if (t == null) continue;
    temps.push(t);
    if (t <= 25) { cDia++; buyNames.push(rows[i].name); }
    else if (t <= 45) { cBaby++; buyNames.push(rows[i].name); }
    else if (t <= 65) { cFair++; }
    else { cTop++; sellNames.push(rows[i].name); }
  }
  const lo = temps.length ? Math.min.apply(null, temps) : null, hi = temps.length ? Math.max.apply(null, temps) : null;
  let summary = '';
  if (buyNames.length && sellNames.length) summary = '多空并存：' + buyNames.length + ' 个偏低估可分批入场（' + buyNames.join('、') + '），' + sellNames.length + ' 个偏高可择机摘苹果（' + sellNames.join('、') + '）。';
  else if (buyNames.length) summary = '整体偏冷：' + buyNames.length + ' 个处于底部区间（' + buyNames.join('、') + '），按温度梯度分批收集。';
  else if (sellNames.length) summary = '整体偏热：' + sellNames.length + ' 个进入地球顶区（' + sellNames.join('、') + '），注意止盈控制回撤。';
  else summary = '当前多数宽基落在合理区间，持有优质核心资产耐心等待催化。';
  if (lo != null && hi != null) summary += ' 温度分布 ' + num(lo, 1) + ' ~ ' + num(hi, 1) + '。';
  box.innerHTML = ''
    + '<div class="dx-sum-top"><span class="dx-sum-total">指数相对位置总览（' + rows.length + ' 个指数）</span>'
    + '  <span class="dx-pill diamond">钻石底区 ' + cDia + '</span><span class="dx-pill baby">婴儿底区 ' + cBaby + '</span>'
    + '  <span class="dx-pill fair">合理区 ' + cFair + '</span><span class="dx-pill top">地球顶区 ' + cTop + '</span></div>'
    + '<div class="dx-sum-text">' + esc(summary) + '</div>';
}

export function renderTab2(self) {
  const b2 = self._data.branch2 || {}, rows = b2.rows || [], cats = ['宽基', '双创', '风格'];
  const catCounts = { all: rows.length };
  cats.forEach((c) => { catCounts[c] = rows.filter((r) => (r.type || '宽基') === c).length; });
  const activeCat = self._b2Cat || 'all', sandbox = !!self._b2Sandbox;
  const body = rows.map((r, i) => {
    const cat = r.type || '宽基';
    if (activeCat !== 'all' && cat !== activeCat) return '';
    const st = self._b2[i], catCls = cat === '双创' ? 'sc' : (cat === '风格' ? 'st' : '');
    const pPct = r.price_pct, pBar = pPct == null ? 0 : Math.max(0, Math.min(100, pPct));
    const pePct = st.pct, peBar = pePct == null ? 0 : Math.max(0, Math.min(100, pePct));
    const peTitle = '分位窗口：' + (r.pe_window_type || '2012起') + '（' + (r.pe_window || '') + ' 起，' + (r.pe_n || 0) + ' 个样本，来源：' + (r.pe_source || '中证指数') + (r.pe_as_of ? '，数据日：' + r.pe_as_of : '') + '）' + (r.note ? ' · ' + r.note : '');
    const staleTag = r.stale_cache && r.pe_as_of ? ' <small class="dx-muted" title="' + escAttr(r.note || '') + '">(' + esc(r.pe_as_of.slice(5)) + '缓存)</small>' : '';
    return '<tr data-i="' + i + '">'
      + '<td><b>' + esc(r.name) + '</b> <span class="dx-muted dx-mono">' + esc(r.code) + '</span>' + staleTag + '</td>'
      + '<td class="c"><span class="dx-cat-pill ' + catCls + '">' + esc(cat) + '</span></td>'
      + '<td class="n">' + (r.close == null ? '<span class="miss">缺失</span>' : ('<b>' + num(r.close, 2) + '</b>' + (r.chg_20d != null ? ' <small class="' + clsNum(r.chg_20d) + '">' + sgn(r.chg_20d, 1) + '%</small>' : ''))) + '</td>'
      + '<td class="n">' + (pPct == null ? '<span class="miss">缺失</span>' : '<span class="dx-mini-temp"><b style="color:' + levelColor(pPct) + '">' + num(pPct, 1) + '%</b><span class="dx-mini-bar"><i style="width:' + pBar.toFixed(0) + '%;background:' + levelColor(pPct) + '"></i></span></span>') + '</td>'
      + (sandbox ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="pe" value="' + fmt2(st.pe) + '"></td>' : '<td class="n"><b>' + (st.pe == null ? '—' : num(st.pe, 2)) + '</b></td>')
      + (sandbox ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="pct" title="' + escAttr(peTitle) + '" value="' + fmt2(st.pct) + '"></td>' : '<td class="n" title="' + escAttr(peTitle) + '">' + (pePct == null ? '<span class="miss">缺失</span>' : '<span class="dx-mini-temp"><b style="color:' + levelColor(pePct) + '">' + num(pePct, 1) + '%</b><span class="dx-mini-bar"><i style="width:' + peBar.toFixed(0) + '%;background:' + levelColor(pePct) + '"></i></span></span> <small class="dx-muted">' + esc(r.pe_window_type || '') + '</small>') + '</td>')
      + (sandbox ? '<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="gdp" value="' + fmt2(st.gdp) + '"></td>' : '<td class="n">' + (st.gdp == null ? '<span class="dx-muted">—</span>' : num(st.gdp, 1) + '%') + '</td>')
      + (sandbox
        ? ('<td class="c"><select class="dx-cell-sel" data-f="cap">' + CAP_OPTS.map((o) => '<option' + (o === st.cap ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
          + '<td class="c"><select class="dx-cell-sel" data-f="hj">' + FLOW_OPTS.map((o) => '<option' + (o === st.hj ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
          + '<td class="c"><select class="dx-cell-sel" data-f="sb">' + FLOW_OPTS.map((o) => '<option' + (o === st.sb ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>'
          + '<td class="c"><select class="dx-cell-sel" data-f="emo">' + EMO_OPTS.map((o) => '<option' + (o === st.emo ? ' selected' : '') + '>' + o + '</option>').join('') + '</select></td>')
        : ('<td class="c">' + sigBadgeHtml(st.cap) + '</td><td class="c">' + sigBadgeHtml(st.hj) + '</td><td class="c">' + sigBadgeHtml(st.sb) + '</td><td class="c">' + sigBadgeHtml(st.emo) + '</td>'))
      + '<td class="n" data-out="temp"></td><td class="c" data-out="zone"></td><td data-out="act"></td><td data-out="one"></td></tr>';
  }).join('');

  self._pane('2').innerHTML = ''
    + '<div class="dx-card"><div class="dx-card-hd">'
    + '  <div class="dx-card-title"><h2>📈 指数相对位置</h2><span class="dx-pill accent">每日自动计算实盘数据</span><span class="dx-card-sub">覆盖宽基 · 双创 · 风格 ' + rows.length + ' 只核心指数点位/估值相对位置与温度判定</span></div>'
    + '  <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">'
    + (sandbox ? '<button type="button" class="dx-btn mini" data-act="b2-reset">↺ 恢复自动实盘值</button>' : '')
    + '    <button type="button" class="dx-btn mini' + (sandbox ? ' primary' : '') + '" data-act="b2-sandbox">' + (sandbox ? '🔒 退出沙盘试算' : '🧪 开启沙盘试算') + '</button></div></div>'
    + (sandbox ? '<div class="dx-sandbox-banner"><span>🧪 当前处于<b>沙盘试算模式</b>：可直接修改 PE / 分位 / 资金情绪信号观察温度变化，退出或点击恢复即还原真实自动计算结果。</span></div>' : '')
    + '  <div class="dx-sc-chips" style="margin-bottom:10px"><button type="button" class="dx-chip' + (activeCat === 'all' ? ' on' : '') + '" data-b2cat="all">全部指数 ' + catCounts.all + '</button>'
    + cats.map((c) => '<button type="button" class="dx-chip' + (activeCat === c ? ' on' : '') + '" data-b2cat="' + escAttr(c) + '">' + esc(c) + ' ' + catCounts[c] + '</button>').join('') + '</div>'
    + '  <div class="dx-summary-strip" data-b2-sum="1" style="margin-bottom:12px"></div>'
    + '  <div class="dx-tbl-wrap" style="max-height:none"><table class="dx-tbl"><thead><tr>'
    + '    <th>指数</th><th class="c">分类</th><th class="n">最新点位 / 20日</th><th class="n">近3年点位位置</th>'
    + '    <th class="n">当前PE</th><th class="n">PE分位%</th><th class="n">估值占GDP%</th>'
    + '    <th class="c">产业资本</th><th class="c">汇金</th><th class="c">社保</th><th class="c">情绪信号</th>'
    + '    <th class="n">大霄温度</th><th class="c">区间定位</th><th>操作判定</th><th>一句话</th></tr></thead><tbody>' + body + '</tbody></table></div>'
    + '  <details class="dx-details"><summary>公式、相对位置窗口与自动派生说明</summary><div class="dx-details-body">'
    + '    <div>大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度（0 冷 ~ 100 热；资金取产业资本/汇金/社保均值）。</div>'
    + '    <div>' + esc(b2.window_note || '') + '</div><div>' + esc(b2.signal_note || '') + '</div>'
    + (b2.source_note ? '<div class="dx-warn">' + esc(b2.source_note) + '</div>' : '')
    + '  </div></details></div>';

  const pane = self._pane('2');
  pane.querySelectorAll('[data-b2cat]').forEach((btn) => { btn.addEventListener('click', () => { self._b2Cat = btn.getAttribute('data-b2cat'); renderTab2(self); }); });
  pane.querySelector('[data-act="b2-sandbox"]').addEventListener('click', () => { self._b2Sandbox = !self._b2Sandbox; renderTab2(self); });
  const resetBtn = pane.querySelector('[data-act="b2-reset"]');
  if (resetBtn) resetBtn.addEventListener('click', () => { self._resetB2State(); renderTab2(self); });
  if (sandbox) {
    pane.querySelector('tbody').addEventListener('input', (ev) => {
      const tr = ev.target.closest('tr');
      if (!tr) return;
      const i = Number(tr.getAttribute('data-i')), f = ev.target.getAttribute('data-f');
      if (!f) return;
      self._b2[i][f] = (f === 'cap' || f === 'hj' || f === 'sb' || f === 'emo') ? ev.target.value : parseInputNumber(ev.target);
      calcB2Row(tr, self._b2[i]); paintB2Summary(self);
    });
  }
  pane.querySelectorAll('tbody tr').forEach((tr) => calcB2Row(tr, self._b2[Number(tr.getAttribute('data-i'))]));
  paintB2Summary(self);
}
