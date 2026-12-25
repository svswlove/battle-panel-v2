// 大霄观测视图 ①（底部区间看板 + 沙盘）与 ②（指数相对位置 + 沙盘表）
import {
  EMO, CAP, EMO_OPTS, CAP_OPTS, FLOW_OPTS, SIM_EMO_OPTS, esc, escAttr, clampPct, num, sgn,
  fmt2, clsNum, zoneOf, pillClsOf, oneLiner, tempOf, levelColor, miniBar, detailsBox,
  parseInputNumber, thermoBarHtml, sigBadgeHtml, indexCodeMeta,
} from './helpers.js';
import { drawMainTempChart } from './charts.js';

const SIM_FIELDS = [
  ['pe', '沪深300 PE', '参考', null], ['pePct', 'PE 历史分位 %', '权重 50%', null], ['gdp', '估值占 GDP %', '巴菲特指标参考', null],
  ['cap', '产业资本动向', '资金 1/3', CAP_OPTS], ['hj', '汇金动向', '资金 1/3', FLOW_OPTS], ['sb', '社保动向', '资金 1/3', FLOW_OPTS],
  ['accounts', '新开户数热度', '情绪 1/4', SIM_EMO_OPTS], ['margin', '融资余额热度', '情绪 1/4', SIM_EMO_OPTS],
  ['funds', '基金发行热度', '情绪 1/4', SIM_EMO_OPTS], ['turnover', '市场成交热度', '情绪 1/4', SIM_EMO_OPTS],
];
const B2_SIG_COLS = [['cap', CAP_OPTS], ['hj', FLOW_OPTS], ['sb', FLOW_OPTS], ['emo', EMO_OPTS]];
const selHtml = (cls, attr, opts, cur) => `<select class="${cls}" ${attr}>${opts.map((o) => `<option${o === cur ? ' selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
const b2Temp = (st) => tempOf(st.pct, EMO[st.emo], (CAP[st.cap] + CAP[st.hj] + CAP[st.sb]) / 3);
const arrow = (v) => (v == null ? '—' : v > 0 ? '↑' : v < 0 ? '↓' : '→');

export function renderTab1(self) {
  const b = self._data.branch1, [zone, act] = zoneOf(b.temp), val = b.valuation || {}, b2Rows = self._data.branch2?.rows || [];
  const dv = b.temp != null && b.temp_prev != null ? b.temp - b.temp_prev : null;
  const d20 = b.temp != null && b.temp_20d_ago != null ? b.temp - b.temp_20d_ago : null;
  const deltas = [['较前一日', clsNum(dv), `${arrow(dv)} ${num(Math.abs(dv || 0), 1)}`], ['近 20 交易日', clsNum(d20), `${arrow(d20)} ${num(Math.abs(d20 || 0), 1)}`], ['指数近 20 日', clsNum(b.index_chg_20d), `${sgn(b.index_chg_20d, 2)}%`]];
  const factorsHtml = (b.factors || []).map((f) => {
    const c = levelColor(f.value), stale = f.key === 'val' && b.pe_stale, st = stale ? `（PE 截至 ${esc(b.pe_as_of || '—')}）` : '';
    return `<div class="dx-fac" title="${escAttr(f.hint + st)}"><div class="dx-fac-top"><span class="dx-fac-name">${esc(f.name)}${stale ? ' <span class="dx-warn">滞后</span>' : ''}</span><span class="dx-fac-w">权重 ${esc(f.weight)}%</span></div><div class="dx-fac-val-row"><span class="dx-fac-v" style="color:${c}">${num(f.value, 1)}</span><span class="dx-fac-contrib">贡献 ${num(f.contrib, 1)}</span></div><div class="dx-fac-track"><i class="dx-fac-fill" style="width:${clampPct(f.value)}%;background:${c}"></i></div><div class="dx-fac-desc">${esc(f.desc)}${st}</div></div>`;
  }).join('');
  const peCards = b2Rows.map((r) => {
    const im = indexCodeMeta(r.code);
    const kAttrs = im.kline ? ` class="dx-pe-name dx-stock-name" data-open-kline="${escAttr(im.tsCode)}" data-open-name="${escAttr(r.name)}" title="点击打开 K 线"` : ' class="dx-pe-name"';
    return `<div class="dx-pe-card" data-ctx="stock" data-code="${escAttr(im.tsCode)}" data-name="${escAttr(r.name)}"><div class="dx-pe-top"><span${kAttrs}>${esc(r.name)} <small class="dx-muted">${esc(r.code)}</small></span><span class="dx-pe-win">${esc(r.type || '宽基')} · ${esc(r.pe_window_type || '2012起')}</span></div><div class="dx-pe-val-row"><span class="dx-pe-val">${r.pe == null ? '—' : `PE ${num(r.pe, 2)}`}</span><span class="dx-pill ${pillClsOf(r.pe_pct)}">PE分位 ${num(r.pe_pct, 1)}%</span></div><div class="dx-pe-bar"><div class="dx-pe-fill" style="width:${clampPct(r.pe_pct).toFixed(1)}%;background:${levelColor(r.pe_pct)}"></div></div><div class="dx-pe-foot"><span>点位 <b>${r.close == null ? '—' : num(r.close, 2)}</b>${r.price_pct == null ? '' : `（3年位置 ${num(clampPct(r.price_pct), 0)}%）`}</span><span>${esc(zoneOf(r.pe_pct)[0])}</span></div></div>`;
  }).join('');

  const s = self._sim || {}, simT = tempOf(s.pePct, (EMO[s.accounts] + EMO[s.margin] + EMO[s.funds] + EMO[s.turnover]) / 4, (CAP[s.cap] + CAP[s.hj] + CAP[s.sb]) / 3);
  const pane1 = self._pane('1');
  pane1.innerHTML = `<div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>市场位置温度</h2><span class="dx-pill accent">真实行情驱动</span><span class="dx-card-sub">${esc(b.index_name || '沪深300')} 日线 + 5 个可复现因子加权</span></div><div class="dx-card-meta">点位 <b>${num(b.index_close, 2)}</b> ｜ 数据日 <b>${esc(b.as_of)}</b>${b.pe_stale ? ` · PE 滞后至 ${esc(b.pe_as_of)}` : ''}</div></div>
    <div class="dx-mp-main"><div class="dx-mp-score"><div class="dx-mp-big"><b style="color:${levelColor(b.temp)}">${num(b.temp, 1)}</b><span>分 / 100</span></div><div class="dx-mp-zone-row"><span class="dx-pill ${pillClsOf(b.temp)}">${esc(zone)}</span><span class="dx-mp-act">${esc(act)}</span></div><div class="dx-delta-list">${deltas.map(([l, c, v]) => `<div class="dx-delta-item"><span>${l}</span><b class="${c}">${v}</b></div>`).join('')}</div></div>
      <div class="dx-mp-right">${thermoBarHtml(b.temp, `当前位置 ${num(b.temp, 1)} 分`, false)}<div class="dx-callout"><span><b>策略结论：</b>${esc(act)} —— ${esc(oneLiner(b.temp))}。</span><span class="dx-muted">越冷越低估 · 越热越谨慎</span></div></div></div>
    <div class="dx-facs">${factorsHtml}</div>
    <div class="dx-chart-hd"><div class="dx-card-title"><b>市场位置温度 与 沪深300 走势对照</b><div class="dx-chart-legend"><span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--chart-1)"></i>温度（左轴 0–100）</span><span class="dx-lg-item"><i class="dx-lg-swatch" style="background:var(--chart-2)"></i>沪深300（右轴）</span></div></div>
      <div class="dx-span-seg" data-pv-glide="pill" data-spans="1">${[1, 2, 3].map((y) => `<button type="button" data-span="${y}"${self._spanYears === y ? ' class="on"' : ''}>近${y}年</button>`).join('')}</div></div>
    <div class="dx-chart" data-chart="1"></div>
    ${detailsBox('算法口径与数据来源说明（点击展开）', [
      '<b>PE 分位窗口差异：</b>中证口径 2012 起，原站为乐咕 2005 起，窗口不同分位不可直接对比。',
      `估值项：中证 index-perf 的 PE ${num(val.pe, 2)}，分位 ${num(val.pct, 2)}%（样本 ${esc(val.n || 0)} 个交易日，自 ${esc(val.first || '—')}）。`,
      b.pe_stale && `<div class="dx-warn">PE 实际数据日 ${esc(b.pe_as_of || '—')}，点位日 ${esc(b.as_of || '—')}（中证当日 PE 尚未发布）。</div>`,
      `${esc(b.method || '')}。价格位置/均线/动量/成交额均来自东财沪深300 日线，不使用未来数据。`,
    ])}</div>
    <div class="dx-card"><details class="dx-sim-fold"><summary class="dx-sim-fold-sum"><div class="dx-sim-fold-left"><h2 style="margin:0;font-size:0.95rem">🧪 底部温度 · 极端情景沙盘推演</h2><span class="dx-pill accent">已按今日实盘自动预填</span><span class="dx-pill ${pillClsOf(simT)}" data-sim-head="1">当前沪深300 推演 ${num(simT, 1)} 分 · ${esc(zoneOf(simT)[0])}</span></div><div class="dx-sim-fold-right"><span>仅作假定压力测试，日常无需手填 · 点击展开调整参数 ▾</span></div></summary>
      <div style="display:flex;justify-content:flex-end;margin-bottom:10px"><button type="button" class="dx-btn mini" data-act="sim-reset">↺ 恢复今日自动实盘值</button></div><div class="dx-sim-grid" data-sim-box="1"></div></details></div>
    <div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>📈 指数相对位置速览</h2><span class="dx-card-sub">宽基 · 双创 · 风格 ${b2Rows.length} 大指数实时估值与近3年点位位置</span></div><div style="display:flex;align-items:center;gap:8px"><span class="dx-card-meta">数据日 <b>${esc(self._data.branch2?.as_of || '—')}</b></span><button type="button" class="dx-btn mini" data-go-tab="2">详情与温度判定 →</button></div></div><div class="dx-pe-grid">${peCards}</div></div>`;

  pane1.onclick = (ev) => {
    if (ev.target.closest('[data-go-tab="2"]')) return self._switchTab('2');
    if (ev.target.closest('[data-act="sim-reset"]')) { self._resetSimState(); return renderSim(self); }
    const sp = ev.target.closest('[data-span]');
    if (!sp) return;
    self._spanYears = Number(sp.getAttribute('data-span')) || 3;
    pane1.querySelectorAll('[data-span]').forEach((x) => x.classList.toggle('on', Number(x.getAttribute('data-span')) === self._spanYears));
    drawMainTempChart(self._root?.querySelector('[data-chart="1"]'), self._data.branch1, self._spanYears);
  };
  renderSim(self);
  drawMainTempChart(self._root?.querySelector('[data-chart="1"]'), self._data.branch1, self._spanYears);
}

export function renderSim(self) {
  const box = self._pane('1')?.querySelector('[data-sim-box="1"]');
  if (!box || !self._sim) return;
  const s = self._sim;
  box.innerHTML = `<div class="dx-kv-list">${SIM_FIELDS.map(([k, lbl, sub, opts]) => `<div class="dx-kv"><label>${lbl} <small>${sub}</small></label>${opts ? selHtml('dx-kv-inp', `data-sim="${k}"`, opts, s[k]) : `<input class="dx-kv-inp" type="text" inputmode="decimal" data-sim="${k}" value="${fmt2(s[k])}">`}</div>`).join('')}</div><div class="dx-sim-out" data-sim-out="1"></div>`;
  box.oninput = (ev) => {
    const el = ev.target, k = el?.getAttribute?.('data-sim');
    if (!k) return;
    self._sim[k] = el.tagName === 'SELECT' ? el.value : parseInputNumber(el);
    paintSimOutput(self);
  };
  paintSimOutput(self);
}

function paintSimOutput(self) {
  const out = self._pane('1')?.querySelector('[data-sim-out="1"]');
  if (!out || !self._sim) return;
  const s = self._sim, capTemp = Math.round(((CAP[s.cap] + CAP[s.hj] + CAP[s.sb]) / 3) * 10) / 10;
  const emoTemp = Math.round(((EMO[s.accounts] + EMO[s.margin] + EMO[s.funds] + EMO[s.turnover]) / 4) * 10) / 10;
  const valPct = s.pePct == null ? null : clampPct(s.pePct), total = tempOf(valPct, emoTemp, capTemp), [zone, act] = zoneOf(total), pCls = pillClsOf(total);
  out.innerHTML = `<div class="dx-sim-hero"><b style="color:${levelColor(total)}">${total == null ? '缺失' : num(total, 1)}</b><div class="lbl">情景测算 · 大霄温度（0 冷 ~ 100 热）</div></div>${thermoBarHtml(total, `测算温度 ${total == null ? '—' : num(total, 1)}`, true)}`
    + `<div class="dx-sim-sub3"><div class="dx-sim-box"><span>估值分位(50%)</span><b>${valPct == null ? '—' : num(valPct, 1)}</b></div><div class="dx-sim-box"><span>情绪温度(30%)</span><b>${num(emoTemp, 1)}</b></div><div class="dx-sim-box"><span>资金温度(20%)</span><b>${num(capTemp, 1)}</b></div></div>`
    + `<div class="dx-callout"><span><span class="dx-pill ${pCls}">${esc(zone)}</span> <b>${esc(act)}</b></span><span class="dx-muted">${esc(oneLiner(total))}</span></div>`;
  const head = self._pane('1').querySelector('[data-sim-head="1"]');
  if (head) { head.className = `dx-pill ${pCls}`; head.textContent = `当前推演 ${total == null ? '缺失' : `${num(total, 1)} 分`} · ${zone}`; }
}

function calcB2Row(tr, st) {
  const t = b2Temp(st), [zone, act] = zoneOf(t);
  tr.querySelector('[data-out="temp"]').innerHTML = miniBar(t);
  tr.querySelector('[data-out="zone"]').innerHTML = `<span class="dx-pill ${pillClsOf(t)}">${esc(zone)}</span>`;
  tr.querySelector('[data-out="act"]').textContent = act;
  tr.querySelector('[data-out="one"]').textContent = oneLiner(t);
}

function paintB2Summary(self) {
  const box = self._pane('2')?.querySelector('[data-b2-sum="1"]');
  if (!box) return;
  const rows = self._data.branch2?.rows || [], buy = [], sell = [], temps = [], cnt = [0, 0, 0, 0];
  rows.forEach((r, i) => {
    const t = b2Temp(self._b2[i]);
    if (t == null) return;
    temps.push(t);
    if (t <= 25) { cnt[0]++; buy.push(r.name); } else if (t <= 45) { cnt[1]++; buy.push(r.name); } else if (t <= 65) cnt[2]++; else { cnt[3]++; sell.push(r.name); }
  });
  let summary = buy.length && sell.length ? `多空并存：${buy.length} 个偏低估可分批入场（${buy.join('、')}），${sell.length} 个偏高可择机摘苹果（${sell.join('、')}）。`
    : buy.length ? `整体偏冷：${buy.length} 个处于底部区间（${buy.join('、')}），按温度梯度分批收集。`
    : sell.length ? `整体偏热：${sell.length} 个进入地球顶区（${sell.join('、')}），注意止盈控制回撤。`
    : '当前多数宽基落在合理区间，持有优质核心资产耐心等待催化。';
  if (temps.length) summary += ` 温度分布 ${num(Math.min(...temps), 1)} ~ ${num(Math.max(...temps), 1)}。`;
  box.innerHTML = `<div class="dx-sum-top"><span class="dx-sum-total">指数相对位置总览（${rows.length} 个指数）</span><span class="dx-pill diamond">钻石底区 ${cnt[0]}</span><span class="dx-pill baby">婴儿底区 ${cnt[1]}</span><span class="dx-pill fair">合理区 ${cnt[2]}</span><span class="dx-pill top">地球顶区 ${cnt[3]}</span></div><div class="dx-sum-text">${esc(summary)}</div>`;
}

export function renderTab2(self) {
  const b2 = self._data.branch2 || {}, rows = b2.rows || [], cats = ['宽基', '双创', '风格'];
  const catCounts = { all: rows.length, ...Object.fromEntries(cats.map((c) => [c, rows.filter((r) => (r.type || '宽基') === c).length])) };
  const activeCat = self._b2Cat || 'all', sandbox = !!self._b2Sandbox;
  const numCell = (f, val, viewHtml, titleAttr = '') => sandbox
    ? `<td class="n"><input class="dx-cell-inp" type="text" inputmode="decimal" data-f="${f}"${titleAttr} value="${fmt2(val)}"></td>` : `<td class="n"${titleAttr}>${viewHtml}</td>`;
  const body = rows.map((r, i) => {
    const cat = r.type || '宽基';
    if (activeCat !== 'all' && cat !== activeCat) return '';
    const st = self._b2[i], catCls = cat === '双创' ? 'sc' : (cat === '风格' ? 'st' : '');
    const peAttr = ` title="${escAttr(`分位窗口：${r.pe_window_type || '2012起'}（${r.pe_window || ''} 起，${r.pe_n || 0} 个样本，来源：${r.pe_source || '中证指数'}${r.pe_as_of ? `，数据日：${r.pe_as_of}` : ''}）${r.note ? ` · ${r.note}` : ''}`)}"`;
    const staleTag = r.stale_cache && r.pe_as_of ? ` <small class="dx-muted" title="${escAttr(r.note || '')}">(${esc(r.pe_as_of.slice(5))}缓存)</small>` : '';
    const im = indexCodeMeta(r.code);
    const nmHtml = im.kline
      ? `<b class="dx-stock-name" data-open-kline="${escAttr(im.tsCode)}" data-open-name="${escAttr(r.name)}" title="点击打开 K 线">${esc(r.name)}</b>`
      : `<b>${esc(r.name)}</b>`;
    return `<tr data-i="${i}" data-ctx="stock" data-code="${escAttr(im.tsCode)}" data-name="${escAttr(r.name)}"><td>${nmHtml} <span class="dx-muted dx-mono">${esc(r.code)}</span>${staleTag}</td><td class="c"><span class="dx-cat-pill ${catCls}">${esc(cat)}</span></td>`
      + `<td class="n">${r.close == null ? '<span class="miss">缺失</span>' : `<b>${num(r.close, 2)}</b>${r.chg_20d != null ? ` <small class="${clsNum(r.chg_20d)}">${sgn(r.chg_20d, 1)}%</small>` : ''}`}</td><td class="n">${miniBar(r.price_pct, '%')}</td>`
      + numCell('pe', st.pe, `<b>${st.pe == null ? '—' : num(st.pe, 2)}</b>`)
      + numCell('pct', st.pct, `${miniBar(st.pct, '%')}${st.pct != null ? ` <small class="dx-muted">${esc(r.pe_window_type || '')}</small>` : ''}`, peAttr)
      + numCell('gdp', st.gdp, st.gdp == null ? '<span class="dx-muted">—</span>' : `${num(st.gdp, 1)}%`)
      + B2_SIG_COLS.map(([f, opts]) => `<td class="c">${sandbox ? selHtml('dx-cell-sel', `data-f="${f}"`, opts, st[f]) : sigBadgeHtml(st[f])}</td>`).join('')
      + '<td class="n" data-out="temp"></td><td class="c" data-out="zone"></td><td data-out="act"></td><td data-out="one"></td></tr>';
  }).join('');

  const pane = self._pane('2');
  pane.innerHTML = `<div class="dx-card"><div class="dx-card-hd"><div class="dx-card-title"><h2>📈 指数相对位置</h2><span class="dx-pill accent">每日自动计算实盘数据</span><span class="dx-card-sub">覆盖宽基 · 双创 · 风格 ${rows.length} 只核心指数点位/估值相对位置与温度判定</span></div>
    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">${sandbox ? '<button type="button" class="dx-btn mini" data-act="b2-reset">↺ 恢复自动实盘值</button>' : ''}<button type="button" class="dx-btn mini${sandbox ? ' primary' : ''}" data-act="b2-sandbox">${sandbox ? '🔒 退出沙盘试算' : '🧪 开启沙盘试算'}</button></div></div>
    ${sandbox ? '<div class="dx-sandbox-banner"><span>🧪 当前处于<b>沙盘试算模式</b>：可直接修改 PE / 分位 / 资金情绪信号观察温度变化，退出或点击恢复即还原真实自动计算结果。</span></div>' : ''}
    <div class="dx-sc-chips" style="margin-bottom:10px"><button type="button" class="dx-chip${activeCat === 'all' ? ' on' : ''}" data-b2cat="all">全部指数 ${catCounts.all}</button>${cats.map((c) => `<button type="button" class="dx-chip${activeCat === c ? ' on' : ''}" data-b2cat="${escAttr(c)}">${esc(c)} ${catCounts[c]}</button>`).join('')}</div>
    <div class="dx-summary-strip" data-b2-sum="1" style="margin-bottom:12px"></div>
    <div class="dx-tbl-wrap" style="max-height:none"><table class="dx-tbl"><thead><tr><th>指数</th><th class="c">分类</th><th class="n">最新点位 / 20日</th><th class="n">近3年点位位置</th><th class="n">当前PE</th><th class="n">PE分位%</th><th class="n">估值占GDP%</th><th class="c">产业资本</th><th class="c">汇金</th><th class="c">社保</th><th class="c">情绪信号</th><th class="n">大霄温度</th><th class="c">区间定位</th><th>操作判定</th><th>一句话</th></tr></thead><tbody>${body}</tbody></table></div>
    ${detailsBox('公式、相对位置窗口与自动派生说明', ['大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度（0 冷 ~ 100 热；资金取产业资本/汇金/社保均值）。', esc(b2.window_note || ''), esc(b2.signal_note || ''), b2.source_note && `<div class="dx-warn">${esc(b2.source_note)}</div>`])}</div>`;

  pane.onclick = (ev) => {
    const cat = ev.target.closest('[data-b2cat]');
    if (cat) { self._b2Cat = cat.getAttribute('data-b2cat'); return renderTab2(self); }
    if (ev.target.closest('[data-act="b2-sandbox"]')) { self._b2Sandbox = !self._b2Sandbox; return renderTab2(self); }
    if (ev.target.closest('[data-act="b2-reset"]')) { self._resetB2State(); renderTab2(self); }
  };
  if (sandbox) {
    pane.querySelector('tbody').oninput = (ev) => {
      const tr = ev.target.closest('tr'), f = ev.target.getAttribute('data-f');
      if (!tr || !f) return;
      const i = Number(tr.getAttribute('data-i'));
      self._b2[i][f] = ['cap', 'hj', 'sb', 'emo'].includes(f) ? ev.target.value : parseInputNumber(ev.target);
      calcB2Row(tr, self._b2[i]); paintB2Summary(self);
    };
  }
  pane.querySelectorAll('tbody tr').forEach((tr) => calcB2Row(tr, self._b2[Number(tr.getAttribute('data-i'))]));
  paintB2Summary(self);
}
