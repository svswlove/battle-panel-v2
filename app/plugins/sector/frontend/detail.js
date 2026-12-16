// 板块卡片 · 详情卡（弹窗与指数层内联共用；含 MA10 偏离度口径与趋势视图）

import { el, esc, heatGrid } from './board.js';
import {
  LV_TAG, SCALE_A, CARD_COLS, clsNum, fmtPctNum,
  ensureScore, attachScore, scoreNoteHtml, ensureConceptMap, conceptBadgesHtml,
  ensurePerfectChart, attachPerfectChart, buildRoleAndPcFilterBar,
  liveBadgeHtml, sparkInner, pxZoneInner,
  secRankTip, buildThead, buildTbody, detailSkeletonHtml,
} from './detail_render.js';
import { mlBadgeHtml } from './mainline_view.js';

const initTableState = () => ({ sortKey: 'd_contrib', dir: 1, roleFilter: 'all', pcOnly: false });

function observeSparks(box) {
  if (typeof ResizeObserver === 'undefined') return null;
  let raf = 0;
  const ro = new ResizeObserver(() => {
    if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (box.__fitSparks) box.__fitSparks(); });
  });
  ro.observe(box);
  return ro;
}

function renderFetched(box, o, [sr, mem, ct, kl], close) {
  attachScore((mem && mem.rows) || []);
  attachPerfectChart((mem && mem.rows) || []);
  paintCard(box, o, sr, mem, ct, kl, initTableState(), close);
}

export function openDetail(o) {
  const { code, name, winN } = o;
  document.getElementById('sector-modal')?.remove();

  const mask = el('div', { class: 'sector-modal', id: 'sector-modal' });
  const box = el('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': `${name || code} 板块详情` });
  mask.append(box);
  document.body.append(mask);

  let closed = false;
  const ro = observeSparks(box);
  const close = () => {
    if (closed) return;
    closed = true;
    mask.remove();
    if (ro) ro.disconnect();
    document.removeEventListener('keydown', escHandler);
    window.__v2Overlay?.pop?.('sector');
  };
  const escHandler = (ev) => {
    if (ev.key === 'Escape' && (!window.__v2Overlay?.top || window.__v2Overlay.top() === 'sector')) close();
  };
  document.addEventListener('keydown', escHandler);
  mask.addEventListener('click', (ev) => { if (ev.target === mask) close(); });
  window.__v2Overlay?.push?.('sector');

  box.innerHTML = `<div class="card-hd"><span class="card-nm">${esc(name || code)}</span><span class="card-sub">${esc(code || '')}</span>`
    + '<div class="card-hd-right"><button class="card-x" aria-label="关闭">✕</button></div></div>' + detailSkeletonHtml('正在加载板块详情…');
  box.querySelector('.card-x').addEventListener('click', close);

  const st = { winN, reqSeq: 0 }, oi = { ...o, winN };
  oi.onPeriodIn = (n) => {
    if (!n || n === st.winN) return;
    st.winN = oi.winN = n;
    const mySeq = ++st.reqSeq;
    box.querySelectorAll('.cp-btn').forEach((b) => b.classList.toggle('on', Number(b.dataset.wn) === n));
    const bodyEl = box.querySelector('.card-body');
    if (bodyEl && !box.querySelector('.sec-body-veil')) {
      let wrap = bodyEl.parentElement;
      if (!wrap?.classList.contains('sec-body-wrap')) {
        wrap = el('div', { class: 'sec-body-wrap' });
        bodyEl.parentNode.insertBefore(wrap, bodyEl);
        wrap.appendChild(bodyEl);
      }
      wrap.appendChild(el('div', { class: 'sec-body-veil', html: `<div class="sec-veil-pill"><i class="sec-spin" aria-hidden="true"></i><span>正在切换 ${n} 日周期…</span></div>` }));
    }
    fetchDetail(o.api, oi).then((res) => {
      if (closed || !mask.isConnected || mySeq !== st.reqSeq) return;
      delete box.dataset.bound;
      renderFetched(box, oi, res, close);
    });
  };

  const initSeq = ++st.reqSeq;
  fetchDetail(o.api, oi).then((res) => { if (!closed && mask.isConnected && initSeq === st.reqSeq) renderFetched(box, oi, res, close); });
  return { close };
}

function fetchDetail(api, { code, winN, date }) {
  const q = (p) => api.get(p).catch((err) => ({ __err: String((err && err.message) || err) }));
  const c = encodeURIComponent(code);
  return Promise.all([
    q(`/series?code=${c}&days=60&period=${winN}`),
    q(`/members/${c}?full=1&period=${winN}`),
    q(`/contrib?code=${c}&period=${winN}${date ? '&date=' + encodeURIComponent(date) : ''}`),
    q(`/api/kline/${encodeURIComponent(code === 'ALL' ? '880008.SH' : code)}?limit=60`),
    ensureScore(api), ensureConceptMap(api), ensurePerfectChart(api),
  ]);
}

export function mountDetail(host, o) {
  if (!host) return { destroy() {} };
  host.textContent = '';
  const mask = el('div', { class: 'sector-modal idx-inline' });
  const box = el('div', { class: 'modal', role: 'region', 'aria-label': `${o.name || o.code} 指数详情`, html: '<div class="loading">加载中…</div>' });
  mask.append(box);
  host.append(mask);
  let dead = false;
  const ro = observeSparks(box);
  fetchDetail(o.api, o).then((res) => {
    if (dead || !box.isConnected) return;
    renderFetched(box, o, res, () => {});
    const rf = box.querySelector('.card-refresh');
    if (rf && o.onRemount) {
      const clone = rf.cloneNode(true);
      rf.replaceWith(clone);
      clone.addEventListener('click', (ev) => { ev.stopPropagation(); o.onRemount(); });
    }
  });
  return { destroy() { dead = true; if (ro) ro.disconnect(); mask.remove(); } };
}

function contribHtml(ct) {
  if (!ct || ct.__err || !ct.ok) {
    return `<div class="rb-empty" style="font-size:11px">${esc((ct && (ct.reason || ct.__err)) || '无分项数据')}<br>（分项需 stock_state 近 31 日快照，仅支持最近约 30 个交易日）</div>`;
  }
  const F_CT = (v) => (v == null || isNaN(v)) ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(3)}‰`;
  const p = ct.parts || {};
  const items = [
    ['涨跌贡献', p.px, '价格变动：a1·(p1−p0)，按活跃市值加权（p=不复权价）。这一项大 = 涨幅驱动。\n注意：与上方「真实涨跌」（板块指数口径，偏等权）不同源；大小票分化时会背离'],
    ['流通股贡献', p.sh, '股本变动（解禁/送转）：p0·a0·(sh1/sh0−1)'],
    ['活跃度贡献', p.act, '换手抬活：p0·a0·(a1/a0 − sh1/sh0)。这一项大 = 换手驱动'],
    ['新股上市', p.new, '当日新入池/首日票的整额 AMV'],
    ...(Math.abs(p.susp || 0) >= 0.01 ? [['停牌/缺数', p.susp, '当日无成交（v9 语义 contrib=0）']] : []),
    ['大盘基准', p.den, 'Δ占比 换分母的效应：−板块昨收AMV × 全A涨幅。窗口越长此项越大'],
  ];
  const mx = Math.max(0.01, ...items.map((x) => Math.abs(x[1] || 0)));
  const body = items.map(([label, raw, tip]) => {
    const val = raw ?? 0, w = Math.min(50, Math.abs(val) / mx * 50), left = val >= 0 ? 50 : 50 - w;
    return `<div class="ctb-row${Math.abs(val) < 0.0005 ? ' zero' : ''}"><span class="ctb-k" title="${esc(tip)}">${label}</span>`
      + `<span class="ctb-bar"><i class="${val > 0 ? 'up' : (val < 0 ? 'down' : '')}" style="left:${left.toFixed(1)}%;width: ${w.toFixed(1)}%"></i></span>`
      + `<span class="ctb-v ${clsNum(val)}">${F_CT(val)}</span></div>`;
  }).join('');

  const s = ct.struct || {}, fp = (v) => (v == null ? '—' : Number(v).toFixed(1) + '%');
  const stHtml = s.n_calc == null ? '' : '<div class="st-metrics">'
    + [['广度', fp(s.breadth), '上涨成分股占比'], ['top1 贡献', fp(s.top1), '最大单只占正向合计'],
      ['有效贡献股', s.eff_n == null ? '—' : s.eff_n + ' 只', '1/Σw²，实际出力只数'], ['参与计算', s.n_calc + ' 只', '两端都有 AMV 的成分']]
      .map(([k, v, t]) => `<div><span class="k">${k}</span><b>${v}</b><i class="t">${t}</i></div>`).join('') + '</div>';

  const top = Array.isArray(ct.top) ? ct.top : [];
  const topHtml = !top.length ? '' : '<div class="top-contrib"><div class="tc-hd">Top 贡献股<span class="tc-sub">Δpp · 区间价格</span></div>'
    + top.map((r) => `<div class="tp-row"><span class="tp-nm" title="${esc(r.code)}">${esc(r.name)}</span>`
      + `<span class="tp-d ${clsNum(r.delta_pp)}">${r.delta_pp == null ? '—' : `${r.delta_pp > 0 ? '+' : ''}${Number(r.delta_pp).toFixed(3)}`}<i>pp</i></span>`
      + `<span class="tp-p ${clsNum(r.px_pct)}">${fmtPctNum(r.px_pct)}</span></div>`).join('') + '</div>';

  return `<div class="ctb">${body}<div class="ctb-sum">合计 <b class="${clsNum(p.total)}">${F_CT(p.total)}</b>`
    + `<span class="ctb-sub">${esc(String(ct.d0 || '').slice(5))}→${esc(String(ct.d1 || '').slice(5))} · ${ct.n} 只${ct.n_bj ? `（剔北交 ${ct.n_bj}）` : ''}</span></div>`
    + `<div class="ctb-note">AMV 涨幅 <b>${fmtPctNum(ct.amv_pct)}</b>　价格涨幅${liveBadgeHtml(ct.px_pct_live, ct.live_phase, ct.px_pct_date, null)} <b>${fmtPctNum(ct.px_pct)}</b>　差额 <b>`
    + `${ct.cmp && ct.cmp.gap != null ? `${ct.cmp.gap > 0 ? '+' : ''}${Number(ct.cmp.gap).toFixed(2)}pp` : '—'}</b></div></div>${stHtml}${topHtml}`;
}

function paintCard(box, o, sr, mem, ct, kl, state, close) {
  const { code, name, level, winN, date } = o;
  const srok = sr && !sr.__err && !sr.error, sdates = (srok && sr.dates) || [];
  const amv = sdates.map((_, i) => (sr.amv && sr.amv[i] != null ? sr.amv[i] / SCALE_A : null));
  const ma = sdates.map((_, i) => (sr.ma && sr.ma[i] != null ? sr.ma[i] / SCALE_A : null));
  const inner = (srok && amv.length) ? sparkInner(amv, ma) : null;
  const kpos = new Map(((kl && !kl.__err && Array.isArray(kl.bars)) ? kl.bars : []).map((b) => [b.t, b]));
  const pick = (f) => sdates.map((d) => { const b = kpos.get(String(d).replace(/-/g, '')); return (b && b[f] != null) ? b[f] : null; });
  const pxInner = sdates.length ? pxZoneInner(pick('c'), pick('yellow'), pick('white')) : null;
  const nAmv = Math.min((srok ? (sr.amv || []).length : 0), winN + 1);
  const lastAmv = nAmv > 0 ? ((sr.amv.slice(-nAmv).reduce((a, b) => a + b, 0) / nAmv) / SCALE_A).toFixed(1) + '亿' : '—';
  const cell = (label, val, cls2) => `<div class="pin-cell"><div class="pin-k">${label}</div><div class="pin-v ${cls2 || ''}">${val}</div></div>`;

  const rows0 = (mem && !mem.__err && Array.isArray(mem.rows)) ? mem.rows.slice() : [];
  const memTotal = (mem && mem.n_total != null) ? mem.n_total : rows0.length;
  const memErr = (mem && mem.__err) || null;
  const secMl = (mem && !mem.__err && mem.sector_mainline) || null;
  const mlV3Tags = secMl ? [
    secMl.macro_theme_name && `赛道：${secMl.macro_theme_name}`,
    secMl.crowd_score != null && `${secMl.crowd_warn ? '拥挤预警 ' : '拥挤分 '}${Number(secMl.crowd_score).toFixed(0)}`,
    secMl.ex_topK_breadth != null && `去头广度 ${(Number(secMl.ex_topK_breadth) * 100).toFixed(0)}%`,
    secMl.echelon_label && secMl.echelon_label !== '无梯队' && secMl.echelon_label,
  ].filter(Boolean) : [];
  const mlDaysTxt = secMl ? (secMl.badge_key === 'broken' ? (secMl.cooldown_left ? `冷却剩 ${secMl.cooldown_left} 日` : '今日走坏出池') : `在池 ${secMl.days_in_pool || 0} 日`) : '';
  const mlNoteHtml = (secMl && secMl.reason)
    ? `<div class="card-ml-note"><b>${esc(`${secMl.grade || 'D'}级 · ${secMl.label || ''}`)}</b> · ${esc(mlDaysTxt)}${mlV3Tags.length ? ` · ${esc(mlV3Tags.join(' · '))}` : ''} ｜ ${esc(secMl.reason)}</div>` : '';

  box.innerHTML = `<div class="card-hd"><span class="card-nm">${esc(name || code)}</span>`
    + `<span class="pin-lv lv-${esc(String(level || '').toLowerCase())}">${LV_TAG[level] || level || ''}</span>${mlBadgeHtml(secMl)}${conceptBadgesHtml(code)}`
    + `<span class="card-sub">${date ? `<b>${esc(date)}</b> · ` : ''}${esc(code)}${srok && sr.n_members != null ? ` · ${sr.n_members}只` : ''}</span>`
    + '<span class="card-periods" role="group" aria-label="周期（与板块页周期选择一致）">'
    + [1, 3, 5, 10, 20].map((n) => `<button class="cp-btn${winN === n ? ' on' : ''}" data-wn="${n}" aria-pressed="${winN === n}" title="切 ${n} 日周期（等于板块页顶部周期按钮，整列表同步）">${n}日</button>`).join('')
    + '</span><span class="card-hd-right"><button class="card-refresh" title="重算本卡：重新拉一次数据（数据出现整列「—」时点它）">↻</button><button class="card-x" aria-label="关闭">✕</button></span></div>'
    + mlNoteHtml
    + `<div class="card-body"><div class="card-left"><div class="card-block"><h4>板块走势（活跃市值 + MA${sr.ma_n || 10}）</h4>`
    + `${inner ? `<svg class="spark spark-amv" viewBox="0 0 320 96">${inner}</svg>` : '<div class="rb-empty">无走势数据</div>'}`
    + `<div class="lg-row"><span class="lg lg-amv"></span>活跃市值<span class="lg lg-ma"></span>MA${sr.ma_n || 10} · 带子<b style="color:var(--up-solid)">红上=多头</b>/<b style="color:var(--down-solid)">绿下=空头</b></div></div>`
    + `<div class="card-block"><h4>板块指数收盘 + 黄白线${code === 'ALL' ? '（全A等权 · 通达信 880008）' : ''}</h4>`
    + `${pxInner ? `<svg class="spark spark-px" viewBox="0 0 320 96">${pxInner}</svg>` : '<div class="rb-empty">无收盘价数据</div>'}`
    + '<div class="lg-row"><span class="lg lg-close"></span>收盘<span class="lg lg-yellow"></span>黄线<span class="lg lg-white"></span>白线<span>｜带子：<b style="color:var(--up-solid)">红=站上两线（多）</b>·<b style="color:var(--down-solid)">绿=跌下两线（空）</b></span></div></div>'
    + `<div class="card-block"><h4>板块数据（${winN} 日）</h4><div class="pin-cells">`
    + cell('活跃市值(均)', lastAmv)
    + cell('区间涨跌(活跃)', srok && sr.amv_pct != null ? fmtPctNum(sr.amv_pct) : '—', clsNum(srok ? sr.amv_pct : null))
    + cell('真实涨跌' + liveBadgeHtml(srok && sr.real_pct_live, sr && sr.live_phase, sr && sr.real_pct_date, sr && sr.real_pct_asof), srok && sr.real_pct != null ? fmtPctNum(sr.real_pct) : '—', clsNum(srok ? sr.real_pct : null))
    + cell('主力净流入', srok && sr.flow_main != null ? `${sr.flow_main > 0 ? '+' : ''}${(sr.flow_main / 10000).toFixed(2)}亿` : '—', clsNum(srok ? sr.flow_main : null))
    + `</div></div><div class="card-block"><h4>活跃市值贡献分项（${winN} 日 · ‰）</h4>${contribHtml(ct)}</div></div>`
    + `<div class="card-right card-block"><h4>成分股（全 ${memTotal} 只 · 按活跃市值排名，点列头排序）${liveBadgeHtml(mem && !mem.__err && mem.real_pct_live, mem && mem.live_phase, mem && mem.real_pct_date, mem && mem.real_pct_asof, '涨跌')}${scoreNoteHtml()}</h4>`
    + `${buildRoleAndPcFilterBar(rows0, state)}<table class="rb-tbl card-tbl"><thead><tr>${buildThead(state)}</tr></thead><tbody>${buildTbody(rows0, state, winN, memErr)}</tbody></table></div></div>`;

  const fitSparks = () => {
    [['svg.spark-amv', (W) => sparkInner(amv, ma, W)], ['svg.spark-px', (W) => pxZoneInner(pick('c'), pick('yellow'), pick('white'), W)]].forEach(([sel, build]) => {
      const s = box.querySelector(sel);
      if (!s) return;
      const W = Math.max(320, Math.round(s.getBoundingClientRect().width || 0));
      if (String(s.dataset.w) === String(W)) return;
      s.dataset.w = String(W);
      s.setAttribute('viewBox', `0 0 ${W} 96`);
      s.innerHTML = build(W) || '';
    });
  };
  fitSparks();
  box.__fitSparks = fitSparks;
  bindCard(box, o, rows0, state, close, o.api, memErr);
}

function bindCard(box, o, rows, state, close, api, memErr) {
  if (box.dataset.bound !== '1') {
    box.dataset.bound = '1';
    box.querySelector('.card-x')?.addEventListener('click', close);
    box.querySelector('.card-refresh')?.addEventListener('click', (ev) => { ev.stopPropagation(); close(); openDetail({ ...o }); });
    box.querySelectorAll('.cp-btn').forEach((b) => b.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const n = Number(b.dataset.wn);
      if (o.onPeriodIn) return o.onPeriodIn(n);
      close();
      if (o.onPeriod) o.onPeriod(n);
    }));
    box.querySelectorAll('[data-sec-concept]').forEach((b) => b.addEventListener('click', (ev) => {
      ev.stopPropagation();
      const slug = b.dataset.secConcept || '';
      if (close) close();
      if (slug) document.dispatchEvent(new CustomEvent('panel:open-card', { detail: { cardId: 'concept.main', args: { slug } }, bubbles: true, cancelable: true }));
    }));
    box.querySelectorAll('.sec-rf-btn[data-rf]').forEach((b) => b.addEventListener('click', () => {
      state.roleFilter = b.dataset.rf || 'all';
      box.querySelectorAll('.sec-rf-btn[data-rf]').forEach((el2) => el2.classList.toggle('on', el2 === b));
      repaint(box, o, rows, state, close, api, memErr);
    }));
    box.querySelector('[data-pc-only]')?.addEventListener('click', (ev) => {
      state.pcOnly = !state.pcOnly;
      ev.currentTarget.classList.toggle('on', !!state.pcOnly);
      repaint(box, o, rows, state, close, api, memErr);
    });
  }
  bindTable(box, o, rows, state, close, api, memErr);
}

function bindTable(box, o, rows, state, close, api, memErr) {
  const { winN, tipShow, tipHide } = o;
  box.querySelectorAll('.sec-rank').forEach((td) => {
    td.addEventListener('mouseenter', (ev) => { const h = secRankTip(td); if (h && tipShow) tipShow(h, ev, false, true); });
    td.addEventListener('mousemove', (ev) => tipShow?.(null, ev, true));
    td.addEventListener('mouseleave', () => tipHide?.());
  });
  const scells = Array.from(box.querySelectorAll('.score-cell'));
  if (scells.length && tipShow) {
    let cache = null, inflight = null, hoverCode = null;
    const ensure = () => cache ? Promise.resolve(cache) : (inflight ||= api.get(`/score_trail?code=${encodeURIComponent(o.code)}&period=${winN}${o.date ? '&date=' + encodeURIComponent(o.date) : ''}`)
      .then((j) => (cache = Object.fromEntries(((j && j.rows) || []).map((r) => [r.code, r.trail || []]))))
      .catch(() => (cache = {})));
    ensure();
    scells.forEach((td) => {
      td.addEventListener('mouseenter', (ev) => {
        hoverCode = td.dataset.code;
        if (cache && Object.keys(cache).length) return tipShow(scoreTipCache(cache, td.dataset.code), ev, false, true);
        tipShow('<div class="hm-hd">评分轨迹计算中…（首次约 2 秒）</div>', ev, false, true);
        ensure().then((map) => { if (hoverCode === td.dataset.code) tipShow(scoreTipCache(map || {}, td.dataset.code), ev, false, true); });
      });
      td.addEventListener('mousemove', (ev) => tipShow(null, ev, true));
      td.addEventListener('mouseleave', () => { hoverCode = null; tipHide?.(); });
    });
  }
  box.querySelectorAll('.card-tbl th.sortable').forEach((h) => h.addEventListener('click', () => {
    const k = h.dataset.k;
    if (state.sortKey === k) state.dir = -state.dir;
    else { state.sortKey = k; state.dir = (CARD_COLS.find((c) => c.k === k) || {}).dir || 1; }
    repaint(box, o, rows, state, close, api, memErr);
  }));
}

function scoreTipCache(map, code) {
  const rows = map[code];
  if (!rows || !rows.length) return '暂无轨迹';
  const vs = rows.map((t) => Number(t[1]));
  const cells = rows.map((t, i) => ({ ds: String(t[0]).slice(5).replace('-', ''), txt: vs[i].toFixed(0), p: 1 - vs[i] / 100 }));
  return heatGrid(`近 ${rows.length} 交易日 · 评分（0-100）`, cells, `格子=当日评分（左→右由上到下）· 红=高分 · 最低 ${Math.min(...vs).toFixed(1)} / 最高 ${Math.max(...vs).toFixed(1)}`);
}

function repaint(box, o, rows, state, close, api, memErr) {
  const tbody = box.querySelector('.card-tbl tbody'), thead = box.querySelector('.card-tbl thead tr');
  if (!tbody || !thead) return;
  thead.innerHTML = buildThead(state);
  tbody.innerHTML = buildTbody(rows, state, o.winN, memErr);
  bindCard(box, o, rows, state, close, api, memErr);
}
