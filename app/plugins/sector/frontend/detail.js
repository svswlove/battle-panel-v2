/**
 * 板块卡片 · 详情卡（点板块弹出）
 *
 * **DOM 与类名逐字照抄 8002** `cardHtml`（app.js:1309，205 行）与 `bindCard`（app.js:1517 起）：
 *   `.card-hd > .card-nm + .pin-lv + .card-sub + .card-periods(.cp-btn) + .card-hd-right(.card-refresh/.card-x)`
 *   `.card-body > .card-left(.card-block × 4) + .card-right.card-block(.card-tbl)`
 *   左侧四块：板块走势（活跃市值+MA10 带子）/ 板块指数收盘+黄白线 / 板块数据(.pin-cells) / 贡献分项(.ctb)
 *   右侧：成分股表（.card-tbl，列头可排序，.dk 四态、.bd 板块标识、.sg 买点徽标、.sec-rank 名次）
 *
 * 契约：
 *   · 只调 v2 已有端点：/series /members/{code}?full=1 /contrib /score_trail
 *     + 兼容层 /api/kline/{code}（板块指数日线，取 c/yellow/white 画黄白线）
 *   · 8002 的「实时口径」没搬：主人 2026-10-22 明确回退，本卡纯收盘口径。
 *   · 颜色全走主题 token（不写新 hex）。
 */

import { el, esc, heatGrid } from './board.js';
import {
  LV_TAG, SCALE_A, CARD_COLS, clsNum, fmtPctNum,
  ensureScore, attachScore, scoreNoteHtml, ensureConceptMap, conceptBadgesHtml,
  liveBadgeHtml, sparkInner, pxZoneInner,
  secRankTip, buildThead, buildTbody, detailSkeletonHtml,
} from './detail_render.js';
import { mlBadgeHtml } from './mainline_view.js';

/* ---------------------------------------------------------------- 详情卡 */

/**
 * 打开详情卡。
 *
 * @param {object} o
 * @param {object} o.api       ctx.api（get 已带 /api/p/sector 前缀；/api/ 开头走绝对路径）
 * @param {string} o.code / o.name / o.level
 * @param {number} o.winN      周期（1/3/5/10/20）
 * @param {string} o.date      当前看盘日（YYYY-MM-DD），只作标注
 * @param {function} o.onPeriod (n) => void   切周期（等于板块页顶部周期按钮）
 * @param {function} o.tipShow / o.tipHide    悬停浮标（复用板块页那一个，禁两套）
 */
export function openDetail(o) {
  const { code, name, winN, date } = o;
  const prev = document.getElementById('sector-modal');
  if (prev) prev.remove();

  const mask = el('div', { class: 'sector-modal', id: 'sector-modal' });
  const box = el('div', { class: 'modal', role: 'dialog', 'aria-modal': 'true', 'aria-label': (name || code) + ' 板块详情' });
  mask.append(box);
  document.body.append(mask);

  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    mask.remove();
    if (ro) ro.disconnect();
    document.removeEventListener('keydown', escHandler);
    const ov = window.__v2Overlay;
    if (ov && ov.pop) ov.pop('sector');
  };
  const escHandler = (ev) => {
    if (ev.key !== 'Escape') return;
    // 浮层栈（2026-10-28）：K 线弹窗可能叠在本详情之上，Esc 只关最上层。
    // 上面的 K 线自己会 stopImmediatePropagation，这里再判一次 top，防注册顺序变化。
    const ov = window.__v2Overlay;
    if (ov && ov.top && ov.top() !== 'sector') return;
    close();
  };
  document.addEventListener('keydown', escHandler);
  mask.addEventListener('click', (ev) => { if (ev.target === mask) close(); });
  const ov = window.__v2Overlay;
  if (ov && ov.push) ov.push('sector');

  box.innerHTML = '<div class="card-hd"><span class="card-nm">' + esc(name || code)
    + '</span><span class="card-sub">' + esc(code || '') + '</span>'
    + '<div class="card-hd-right"><button class="card-x" aria-label="关闭">✕</button></div></div>'
    + detailSkeletonHtml('正在加载板块详情…');
  box.querySelector('.card-x').addEventListener('click', close);

  // 弹窗宽度变化（窗口缩放）→ 两张走势图按新宽度重画（paintCard 里落的 __fitSparks）
  let ro = null;
  if (typeof ResizeObserver !== 'undefined') {
    let raf = 0;
    ro = new ResizeObserver(() => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; if (box.__fitSparks) box.__fitSparks(); });
    });
    ro.observe(box);
  }

  // 2026-10-30（主人标注 53「板块详情内切换显示周期时，就只切换详情内的周期」）：
  //   原来点周期 = close() + onPeriod(n) → 板块页全局周期跟着变、整页重算，关掉详情后回不去。
  //   现在详情自己持一份 winN：点周期只重拉本卡的 /series /members /contrib 再重画，不关窗、不动全局。
  const st = { winN: winN, reqSeq: 0 };
  const oi = Object.assign({}, o, { winN: winN });
  const reloadIn = (n) => {
    if (!n || n === st.winN) return;
    st.winN = n; oi.winN = n;
    const mySeq = ++st.reqSeq;
    box.querySelectorAll('.cp-btn').forEach((b) => {
      b.classList.toggle('on', Number(b.dataset.wn) === n);
    });
    const bodyEl = box.querySelector('.card-body');
    let veil = box.querySelector('.sec-body-veil');
    if (bodyEl && !veil) {
      let wrap = bodyEl.parentElement;
      if (!wrap || !wrap.classList.contains('sec-body-wrap')) {
        wrap = el('div', { class: 'sec-body-wrap' });
        bodyEl.parentNode.insertBefore(wrap, bodyEl);
        wrap.appendChild(bodyEl);
      }
      veil = el('div', { class: 'sec-body-veil' });
      veil.innerHTML = '<div class="sec-veil-pill"><i class="sec-spin" aria-hidden="true"></i><span>正在切换 ' + n + ' 日周期…</span></div>';
      wrap.appendChild(veil);
    }
    fetchDetail(o.api, oi).then(([sr2, mem2, ct2, kl2]) => {
      if (closed || !mask.isConnected || mySeq !== st.reqSeq) return;
      delete box.dataset.bound;      // paintCard 重建整块 DOM → 允许重绑事件
      attachScore((mem2 && mem2.rows) || []);
      paintCard(box, oi, sr2, mem2, ct2, kl2, { sortKey: 'd_contrib', dir: 1, roleFilter: 'all' }, close);
    });
  };
  oi.onPeriodIn = reloadIn;

  const initSeq = ++st.reqSeq;
  fetchDetail(o.api, oi).then(([sr, mem, ct, kl]) => {
    if (closed || !mask.isConnected || initSeq !== st.reqSeq) return;
    attachScore((mem && mem.rows) || []);
    paintCard(box, oi, sr, mem, ct, kl, { sortKey: 'd_contrib', dir: 1, roleFilter: 'all' }, close);
  });

  return { close };
}

/** 四个只读端点一次取齐（弹卡与内联详情共用，禁两套取数）。 */
function fetchDetail(api, o) {
  const { code, winN, date } = o;
  const q = (p) => api.get(p).catch((err) => ({ __err: String((err && err.message) || err) }));
  // 全A 没有交易所指数码，全站全A 一律用通达信 **880008（全A等权）**：
  //   实时卡指数别名 AMV_CODE_ALIAS「880008.SH → ALL」、复盘指数卡 INDEX_CARDS、
  //   state_tree 形态 K 线（sh880008）、盘中卡恐慌图叠的全A 日涨跌。
  // 2026-11-01 主人：「全A 跟实时页面用一样的口径，通达信 8800XX」——所以收盘价图也走 880008，
  // 不再直接短路。注意它只供「收盘价 + 黄白线」这一张图，本卡的活跃市值/占比重口径不变。
  const klCode = code === 'ALL' ? '880008.SH' : code;
  const kl = q('/api/kline/' + encodeURIComponent(klCode) + '?limit=60');
  return Promise.all([
    q('/series?code=' + encodeURIComponent(code) + '&days=60&period=' + winN),
    q('/members/' + encodeURIComponent(code) + '?full=1&period=' + winN),
    q('/contrib?code=' + encodeURIComponent(code) + '&period=' + winN + (date ? '&date=' + encodeURIComponent(date) : '')),
    kl,
    ensureScore(api),          // 永不会 reject：score 插件缺失也只降级成「无打分数据」
    ensureConceptMap(api),     // 永不会 reject：concept 插件缺失也静默降级
  ]);
}

/**
 * 内联详情（照 8002 `renderIdxDetail`：指数层右栏就地把详情画进 `.list li.idx-detail`）。
 *
 * 复用同一个 `paintCard` / `bindCard`（禁两套渲染）：宿主 `<li class="idx-detail">` 里放一个
 * `.sector-modal.idx-inline > .modal`，CSS 把浮层样式改回静态块（见 legacy.css.js 的 .idx-inline），
 * 于是 `.sector-modal .card-*` 那整批规则原样生效，不需要再写一份卡内样式。
 *
 * @param {HTMLElement} host  <li class="idx-detail">
 * @param {object} o          同 openDetail（api/code/name/level/winN/date/onPeriod/tipShow/tipHide/onRemount）
 */
export function mountDetail(host, o) {
  if (!host) return { destroy() {} };
  host.textContent = '';
  const mask = el('div', { class: 'sector-modal idx-inline' });
  const box = el('div', { class: 'modal', role: 'region', 'aria-label': (o.name || o.code) + ' 指数详情' });
  mask.append(box);
  host.append(mask);
  box.innerHTML = '<div class="loading">加载中…</div>';

  let dead = false;
  const noop = () => {};
  // 栏宽变化（右栏宽度、窗口缩放）→ 两张走势图按新宽度重画；不重画表格（500 行重建很贵）
  let ro = null;
  if (typeof ResizeObserver !== 'undefined') {
    let raf = 0;
    ro = new ResizeObserver(() => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; if (box.__fitSparks) box.__fitSparks(); });
    });
    ro.observe(box);
  }
  fetchDetail(o.api, o).then(([sr, mem, ct, kl]) => {
    if (dead || !box.isConnected) return;
    attachScore((mem && mem.rows) || []);
    paintCard(box, o, sr, mem, ct, kl, { sortKey: 'd_contrib', dir: 1, roleFilter: 'all' }, noop);
    // 内联场景「↻ 重算」= 原地重挂（弹卡版是关掉再开一张）；✕ 由 CSS 隐藏。
    const rf = box.querySelector('.card-refresh');
    if (rf && o.onRemount) {
      const clone = rf.cloneNode(true);
      rf.replaceWith(clone);
      clone.addEventListener('click', (ev) => { ev.stopPropagation(); o.onRemount(); });
    }
  });

  return { destroy() { dead = true; if (ro) ro.disconnect(); mask.remove(); } };
}

/** 画整张卡（8002 `cardHtml` 的 DOM 结构逐字）。 */
function paintCard(box, o, sr, mem, ct, kl, state, close) {
  const { code, name, level, winN, date } = o;
  const srok = sr && !sr.__err && !sr.error;

  // 走势：8002 只画 want = dates.slice(show_start, dayB+1)；这里取最近 60 日全段
  const sdates = (srok && sr.dates) ? sr.dates : [];
  const amv = sdates.map((d, i) => (sr.amv && sr.amv[i] != null ? sr.amv[i] / SCALE_A : null));
  const ma = sdates.map((d, i) => (sr.ma && sr.ma[i] != null ? sr.ma[i] / SCALE_A : null));
  const inner = (srok && amv.length) ? sparkInner(amv, ma) : null;

  // 板块指数收盘 + 黄白线（8002 走 /api/board_kline；v2 用兼容层 /api/kline，字段在 bar 上）
  const kb = (kl && !kl.__err && Array.isArray(kl.bars)) ? kl.bars : [];
  const kpos = new Map(kb.map((b) => [b.t, b]));
  const kd = (d) => String(d).replace(/-/g, '');
  const pick = (f) => sdates.map((d) => {
    const b = kpos.get(kd(d));
    return (b && b[f] != null) ? b[f] : null;
  });
  const pxInner = sdates.length ? pxZoneInner(pick('c'), pick('yellow'), pick('white')) : null;

  // 板块数据四格（8002：活跃市值(均) 取最近 winN+1 日均值）
  const nAmv = Math.min((srok ? (sr.amv || []).length : 0), winN + 1);
  const lastAmv = nAmv > 0
    ? ((sr.amv.slice(-nAmv).reduce((a, b) => a + b, 0) / nAmv) / SCALE_A).toFixed(1) + '亿'
    : '—';
  const cell = (label, val, cls2) => '<div class="pin-cell"><div class="pin-k">' + label
    + '</div><div class="pin-v ' + (cls2 || '') + '">' + val + '</div></div>';

  // 贡献分项（8002 ctInner 逐字）
  const F_CT = (v) => (v == null || isNaN(v)) ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(3) + '‰';
  const ctInner = (() => {
    if (!ct || ct.__err || !ct.ok) {
      return '<div class="rb-empty" style="font-size:11px">' + esc((ct && (ct.reason || ct.__err)) || '无分项数据')
        + '<br>（分项需 stock_state 近 31 日快照，仅支持最近约 30 个交易日）</div>';
    }
    const p = ct.parts || {};
    const items = [
      ['涨跌贡献', p.px, '价格变动：a1·(p1−p0)，按活跃市值加权（p=不复权价）。这一项大 = 涨幅驱动。\n'
        + '注意：与上方「真实涨跌」（板块指数口径，偏等权）不同源；大小票分化时会背离'],
      ['流通股贡献', p.sh, '股本变动（解禁/送转）：p0·a0·(sh1/sh0−1)'],
      ['活跃度贡献', p.act, '换手抬活：p0·a0·(a1/a0 − sh1/sh0)。这一项大 = 换手驱动'],
      ['新股上市', p.new, '当日新入池/首日票的整额 AMV'],
    ];
    if (Math.abs(p.susp || 0) >= 0.01) items.push(['停牌/缺数', p.susp, '当日无成交（v9 语义 contrib=0）']);
    items.push(['大盘基准', p.den, 'Δ占比 换分母的效应：−板块昨收AMV × 全A涨幅。窗口越长此项越大']);
    const mx = Math.max.apply(null, items.map((x) => Math.abs(x[1] || 0)).concat([0.01]));
    const body = items.map((it) => {
      const val = (it[1] == null ? 0 : it[1]);
      const w = Math.min(50, Math.abs(val) / mx * 50);
      const left = val >= 0 ? 50 : 50 - w;
      const dir = val > 0 ? 'up' : (val < 0 ? 'down' : '');
      return '<div class="ctb-row' + (Math.abs(val) < 0.0005 ? ' zero' : '') + '">'
        + '<span class="ctb-k" title="' + esc(it[2] || '') + '">' + it[0] + '</span>'
        + '<span class="ctb-bar"><i class="' + dir + '" style="left:' + left.toFixed(1)
        + '%;width: ' + w.toFixed(1) + '%"></i></span>'
        + '<span class="ctb-v ' + clsNum(val) + '">' + F_CT(val) + '</span></div>';
    }).join('');
    return '<div class="ctb">' + body
      + '<div class="ctb-sum">合计 <b class="' + clsNum(p.total) + '">' + F_CT(p.total) + '</b>'
      + '<span class="ctb-sub">' + esc(String(ct.d0 || '').slice(5)) + '→' + esc(String(ct.d1 || '').slice(5))
      + ' · ' + ct.n + ' 只' + (ct.n_bj ? '（剔北交 ' + ct.n_bj + '）' : '') + '</span></div>'
      + '<div class="ctb-note">AMV 涨幅 <b>' + fr2(ct.amv_pct) + '</b>　价格涨幅'
      + liveBadgeHtml(ct.px_pct_live, ct.live_phase, ct.px_pct_date, null) + ' <b>'
      + fr2(ct.px_pct) + '</b>　差额 <b>' + (ct.cmp && ct.cmp.gap != null
        ? ((ct.cmp.gap > 0 ? '+' : '') + Number(ct.cmp.gap).toFixed(2) + 'pp') : '—')
      + '</b></div>'
      + '</div>'
      + structBlock(ct)
      + topBlock(ct);
  })();

  function fr2(v) {
    return v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%';
  }

  /* 结构指标（2026-10-27 补，对齐参考站点「资金结构」）：
   * 价格区间 / 广度 / top1 贡献 / 有效贡献股数。全部由后端按同期窗口算好。 */
  function structBlock(ct) {
    const s = (ct && ct.struct) || {};
    if (!s || s.n_calc == null) return '';
    const fp = (v) => (v == null ? '—' : Number(v).toFixed(1) + '%');
    return '<div class="st-metrics">'
      + '<div><span class="k">广度</span><b>' + fp(s.breadth) + '</b>'
      + '<i class="t">上涨成分股占比</i></div>'
      + '<div><span class="k">top1 贡献</span><b>' + fp(s.top1) + '</b>'
      + '<i class="t">最大单只占正向合计</i></div>'
      + '<div><span class="k">有效贡献股</span><b>' + (s.eff_n == null ? '—' : s.eff_n + ' 只') + '</b>'
      + '<i class="t">1/Σw²，实际出力只数</i></div>'
      + '<div><span class="k">参与计算</span><b>' + s.n_calc + ' 只</b>'
      + '<i class="t">两端都有 AMV 的成分</i></div>'
      + '</div>';
  }

  /* Top 贡献股：谁在拉这个板块。 */
  function topBlock(ct) {
    const t = (ct && Array.isArray(ct.top)) ? ct.top : [];
    if (!t.length) return '';
    const fp = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(3));
    const fr = (v) => (v == null ? '—' : (v > 0 ? '+' : '') + Number(v).toFixed(2) + '%');
    const rows = t.map((r) => '<div class="tp-row">'
      + '<span class="tp-nm" title="' + esc(r.code) + '">' + esc(r.name) + '</span>'
      + '<span class="tp-d ' + clsNum(r.delta_pp) + '">' + fp(r.delta_pp) + '<i>pp</i></span>'
      + '<span class="tp-p ' + clsNum(r.px_pct) + '">' + fr(r.px_pct) + '</span>'
      + '</div>').join('');
    return '<div class="top-contrib"><div class="tc-hd">Top 贡献股'
      + '<span class="tc-sub">Δpp · 区间价格</span></div>' + rows + '</div>';
  }

  // 成分股
  const rows0 = (mem && !mem.__err && Array.isArray(mem.rows)) ? mem.rows.slice() : [];
  const memTotal = (mem && mem.n_total != null) ? mem.n_total : rows0.length;
  const memErr = (mem && mem.__err) || null;

  const secMl = (mem && !mem.__err && mem.sector_mainline) || null;
  const mlDaysTxt = secMl
    ? (secMl.badge_key === 'broken'
      ? (secMl.cooldown_left ? ('冷却剩 ' + secMl.cooldown_left + ' 日') : '今日走坏出池')
      : ('在池 ' + (secMl.days_in_pool || 0) + ' 日'))
    : '';
  const mlV3Tags = [];
  if (secMl && secMl.macro_theme_name) mlV3Tags.push('赛道：' + secMl.macro_theme_name);
  if (secMl && secMl.crowd_score != null) {
    mlV3Tags.push((secMl.crowd_warn ? '拥挤预警 ' : '拥挤分 ') + Number(secMl.crowd_score).toFixed(0));
  }
  if (secMl && secMl.ex_topK_breadth != null) {
    mlV3Tags.push('去头广度 ' + (Number(secMl.ex_topK_breadth) * 100).toFixed(0) + '%');
  }
  if (secMl && secMl.echelon_label && secMl.echelon_label !== '无梯队') mlV3Tags.push(secMl.echelon_label);
  const mlNoteHtml = (secMl && secMl.reason)
    ? '<div class="card-ml-note"><b>' + esc((secMl.grade || 'D') + '级 · ' + (secMl.label || ''))
      + '</b> · ' + esc(mlDaysTxt)
      + (mlV3Tags.length ? (' · ' + esc(mlV3Tags.join(' · '))) : '')
      + ' ｜ ' + esc(secMl.reason) + '</div>'
    : '';
  let nLead = 0, nCore = 0;
  for (const r of rows0) {
    const k = r.role && r.role.key;
    if (k === 'leader') nLead++;
    else if (k === 'core') nCore++;
  }
  const rfCur = state.roleFilter || 'all';
  const roleFilterBar = (nLead + nCore > 0)
    ? '<div class="sec-role-filter" role="group" aria-label="龙头中军筛选">'
      + [
        { k: 'all', t: '全部 (' + rows0.length + ')' },
        { k: 'lc', t: '龙头/中军 (' + (nLead + nCore) + ')' },
        { k: 'leader', t: '仅龙头 (' + nLead + ')' },
        { k: 'core', t: '仅中军 (' + nCore + ')' },
      ].map((f) => '<button type="button" class="sec-rf-btn' + (rfCur === f.k ? ' on' : '')
        + '" data-rf="' + f.k + '">' + f.t + '</button>').join('')
      + '</div>'
    : '';

  const lvCls = 'lv-' + String(level || '').toLowerCase();
  box.innerHTML = '<div class="card-hd">'
    + '<span class="card-nm">' + esc(name || code) + '</span>'
    + '<span class="pin-lv ' + esc(lvCls) + '">' + (LV_TAG[level] || level || '') + '</span>'
    + mlBadgeHtml(secMl)
    + conceptBadgesHtml(code)
    + '<span class="card-sub">' + (date ? '<b>' + esc(date) + '</b> · ' : '')
    + esc(code) + (srok && sr.n_members != null ? ' · ' + sr.n_members + '只' : '') + '</span>'
    + '<span class="card-periods" role="group" aria-label="周期（与板块页周期选择一致）">'
    + [1, 3, 5, 10, 20].map((n) => '<button class="cp-btn' + (winN === n ? ' on' : '') + '" data-wn="' + n
      + '" aria-pressed="' + (winN === n ? 'true' : 'false')
      + '" title="切 ' + n + ' 日周期（等于板块页顶部周期按钮，整列表同步）">' + n + '日</button>').join('')
    + '</span>'
    + '<span class="card-hd-right">'
    + '<button class="card-refresh" title="重算本卡：重新拉一次数据（数据出现整列「—」时点它）">↻</button>'
    + '<button class="card-x" aria-label="关闭">✕</button></span></div>'
    + mlNoteHtml
    + '<div class="card-body">'
    + '<div class="card-left">'
    + '<div class="card-block">'
    + '<h4>板块走势（活跃市值 + MA' + (sr.ma_n || 10) + '）</h4>'
    + (inner ? '<svg class="spark spark-amv" viewBox="0 0 320 96">' + inner + '</svg>' : '<div class="rb-empty">无走势数据</div>')
    + '<div class="lg-row"><span class="lg lg-amv"></span>活跃市值<span class="lg lg-ma"></span>MA'
    + (sr.ma_n || 10) + ' · 带子<b style="color:var(--up-solid)">红上=多头</b>/<b style="color:var(--down-solid)">绿下=空头</b></div>'
    + '</div>'
    + '<div class="card-block">'
    + '<h4>板块指数收盘 + 黄白线' + (code === 'ALL' ? '（全A等权 · 通达信 880008）' : '') + '</h4>'
    + (pxInner ? '<svg class="spark spark-px" viewBox="0 0 320 96">' + pxInner + '</svg>' : '<div class="rb-empty">无收盘价数据</div>')
    + '<div class="lg-row"><span class="lg lg-close"></span>收盘<span class="lg lg-yellow"></span>黄线<span class="lg lg-white"></span>白线'
    + '<span>｜带子：<b style="color:var(--up-solid)">红=站上两线（多）</b>·<b style="color:var(--down-solid)">绿=跌下两线（空）</b></span></div>'
    + '</div>'
    + '<div class="card-block">'
    + '<h4>板块数据（' + winN + ' 日）</h4>'
    + '<div class="pin-cells">'
    + cell('活跃市值(均)', lastAmv)
    + cell('区间涨跌(活跃)', srok && sr.amv_pct != null ? fmtPctNum(sr.amv_pct) : '—', clsNum(srok ? sr.amv_pct : null))
    + cell('真实涨跌' + liveBadgeHtml(srok && sr.real_pct_live, sr && sr.live_phase, sr && sr.real_pct_date, sr && sr.real_pct_asof),
      srok && sr.real_pct != null ? fmtPctNum(sr.real_pct) : '—', clsNum(srok ? sr.real_pct : null))
    + cell('主力净流入', srok && sr.flow_main != null ? (sr.flow_main > 0 ? '+' : '') + (sr.flow_main / 10000).toFixed(2) + '亿' : '—',
      clsNum(srok ? sr.flow_main : null))
    + '</div></div>'
    + '<div class="card-block">'
    + '<h4>活跃市值贡献分项（' + winN + ' 日 · ‰）</h4>' + ctInner
    + '</div></div>'
    + '<div class="card-right card-block">'
    + '<h4>成分股（全 ' + memTotal + ' 只 · 按活跃市值排名，点列头排序）'
    + liveBadgeHtml(mem && !mem.__err && mem.real_pct_live, mem && mem.live_phase, mem && mem.real_pct_date, mem && mem.real_pct_asof, '涨跌')
    + scoreNoteHtml() + '</h4>'
    + roleFilterBar
    + '<table class="rb-tbl card-tbl"><thead><tr>' + buildThead(state) + '</tr></thead><tbody>'
    + buildTbody(rows0, state, winN, memErr) + '</tbody></table>'
    + '</div></div>';

  // 2026-11-01（主人：宽栏里图只占中间 320px，两边空着）：SVG 按实际栏宽重画。
  // viewBox 跟着像素走（320×96 → W×96），线条/字号保持 1:1 —— 不用 preserveAspectRatio=none
  // 拉伸（会把字撑宽），也不靠等比放大（会把 10px 标签放到 17px）。
  // 栏宽变了就重画（ResizeObserver 在挂载处绑定，调的是本函数）。
  const fitSparks = () => {
    const fit = (sel, build) => {
      const s = box.querySelector(sel);
      if (!s) return;
      const w = Math.round(s.getBoundingClientRect().width || 0);
      const W = Math.max(320, w || 0);
      if (String(s.dataset.w) === String(W)) return;
      s.dataset.w = String(W);
      s.setAttribute('viewBox', '0 0 ' + W + ' 96');
      s.innerHTML = build(W) || '';
    };
    fit('svg.spark-amv', (W) => sparkInner(amv, ma, W));
    fit('svg.spark-px', (W) => pxZoneInner(pick('c'), pick('yellow'), pick('white'), W));
  };
  fitSparks();
  box.__fitSparks = fitSparks;

  bindCard(box, o, rows0, state, close, api_placeholder(o), memErr);
}

/* api 从 o 取（paintCard 的签名保持 8002 形态，不额外传第 8 个参数） */
function api_placeholder(o) { return o.api; }

/**
 * 卡片事件绑定（8002 `bindCard`）：卡头按钮只绑一次，表头与悬停列每次重画后重绑。
 */
function bindCard(box, o, rows, state, close, api, memErr) {
  const { winN, tipShow, tipHide, onPeriod } = o;

  if (box.dataset.bound !== '1') {
    box.dataset.bound = '1';

    const x = box.querySelector('.card-x');
    if (x) x.addEventListener('click', close);

    // 右上角「↻ 重算」：重新拉一次（等价于重开本卡）
    const rf = box.querySelector('.card-refresh');
    if (rf) rf.addEventListener('click', (ev) => {
      ev.stopPropagation();
      close();
      openDetail(Object.assign({}, o));
    });

    // 标题栏内直接切周期（2026-10-30 标注 53）：详情自己有周期时只重算详情；
    //   没有（内联指数详情等旧入口）才退回「关窗 + 改全局周期」。
    box.querySelectorAll('.cp-btn').forEach((b) => {
      b.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const n = Number(b.dataset.wn);
        if (o.onPeriodIn) { o.onPeriodIn(n); return; }
        close();
        if (onPeriod) onPeriod(n);
      });
    });

    box.querySelectorAll('[data-sec-concept]').forEach((b) => {
      b.addEventListener('click', (ev) => {
        ev.stopPropagation();
        const slug = b.dataset.secConcept || '';
        if (close) close();
        if (slug) document.dispatchEvent(new CustomEvent('panel:open-card', { detail: { cardId: 'concept.main', args: { slug } }, bubbles: true, cancelable: true }));
      });
    });

    box.querySelectorAll('.sec-rf-btn').forEach((b) => {
      b.addEventListener('click', () => {
        state.roleFilter = b.dataset.rf || 'all';
        box.querySelectorAll('.sec-rf-btn').forEach((x) => {
          x.classList.toggle('on', x === b);
        });
        repaint(box, o, rows, state, close, api, memErr);
      });
    });
  }

  bindTable(box, o, rows, state, close, api, memErr);
}

/** 表头排序 + 两个悬停列（sec-rank / score-cell）；每次重画 tbody/thead 后必须重绑。 */
function bindTable(box, o, rows, state, close, api, memErr) {
  const { winN, tipShow, tipHide } = o;

  // 板块内名次悬停：近 30 日名次色格图（与「在榜 / 评分」共用 heatGrid）
  box.querySelectorAll('.sec-rank').forEach((td) => {
    td.addEventListener('mouseenter', (ev) => {
      const html = secRankTip(td);
      if (!html || !tipShow) return;
      tipShow(html, ev, false, true);
    });
    td.addEventListener('mousemove', (ev) => tipShow && tipShow(null, ev, true));
    td.addEventListener('mouseleave', () => tipHide && tipHide());
  });

  // 评分列悬停：轨迹懒取（首次约 2 秒），拿到前先显示「计算中」
  const scells = Array.from(box.querySelectorAll('.score-cell'));
  if (scells.length && tipShow) {
    const dsel = o.date || '';
    let cache = null;
    let inflight = null;
    const ensure = () => {
      if (cache) return Promise.resolve(cache);
      if (!inflight) {
        inflight = api.get('/score_trail?code=' + encodeURIComponent(o.code)
          + '&period=' + winN + (dsel ? '&date=' + encodeURIComponent(dsel) : ''))
          .then((j) => {
            const map = {};
            for (const r of ((j && j.rows) || [])) map[r.code] = r.trail || [];
            cache = map;
            return map;
          })
          .catch(() => { cache = {}; return {}; });
      }
      return inflight;
    };
    ensure();                                   // 后台预取
    let hoverCode = null;
    scells.forEach((td) => {
      td.addEventListener('mouseenter', (ev) => {
        hoverCode = td.dataset.code;
        if (cache && Object.keys(cache).length) {
          tipShow(scoreTipCache(cache, td.dataset.code), ev, false, true);
          return;
        }
        tipShow('<div class="hm-hd">评分轨迹计算中…（首次约 2 秒）</div>', ev, false, true);
        ensure().then((map) => {
          if (hoverCode !== td.dataset.code) return;
          tipShow(scoreTipCache(map || {}, td.dataset.code), ev, false, true);
        });
      });
      td.addEventListener('mousemove', (ev) => tipShow(null, ev, true));
      td.addEventListener('mouseleave', () => { hoverCode = null; tipHide && tipHide(); });
    });
  }

  // 列头排序（与 8002 同一套：同列再点翻转，异列取该列默认方向）
  box.querySelectorAll('.card-tbl th.sortable').forEach((h) => {
    h.addEventListener('click', () => {
      const k = h.dataset.k;
      if (state.sortKey === k) state.dir = -state.dir;
      else {
        state.sortKey = k;
        state.dir = (CARD_COLS.find((c) => c.k === k) || {}).dir || 1;
      }
      repaint(box, o, rows, state, close, api, memErr);
    });
  });
}

/** 评分轨迹 → 色格图（8002 `scoreTip`，从 board.js 借 heatGrid）。 */
function scoreTipCache(map, code) {
  const rows = map[code];
  if (!rows || !rows.length) return '暂无轨迹';
  const cells = rows.map((t) => {
    const v = Number(t[1]);
    return { ds: String(t[0]).slice(5).replace('-', ''), txt: v.toFixed(0), p: 1 - v / 100 };
  });
  const vs = rows.map((t) => Number(t[1]));
  return heatGrid('近 ' + rows.length + ' 交易日 · 评分（0-100）', cells,
    '格子=当日评分（左→右由上到下）· 红=高分 · 最低 ' + Math.min.apply(null, vs).toFixed(1)
    + ' / 最高 ' + Math.max.apply(null, vs).toFixed(1));
}

/** 只重画表格（排序切换），不重新取数。 */
function repaint(box, o, rows, state, close, api, memErr) {
  const { winN } = o;
  const tbody = box.querySelector('.card-tbl tbody');
  const thead = box.querySelector('.card-tbl thead tr');
  if (!tbody || !thead) return;
  thead.innerHTML = buildThead(state);
  tbody.innerHTML = buildTbody(rows, state, winN, memErr);
  // 重绑（表头 + 两个悬停列），换表后旧监听随节点一起丢弃
  bindCard(box, o, rows, state, close, api, memErr);
}
