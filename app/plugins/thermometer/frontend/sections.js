// 情绪温度计 · 主渲染视图（从 frontend.js 拆出）

import {
  BANDS, PANIC_WINDOW, PCT_MIN_SAMPLE, BREAK_FALLBACK,
  num, pctRank, burstRate, decide, bandOf,
  fmt, fmtPct, fmtAmt, fmtDelta, md, el, sec,
} from './helpers.js';
import { drawChart } from './charts.js';

export function renderThermometer({ root, bar, stamp, d, calm }) {
  const { emotion, panic, meta, today, hist, prev, pdates, panicErr, dims, dimsErr } = d;
  hasPainted = true;
  root.textContent = '';
  root.append(bar);

  const breakDate = (meta && meta.break_from) || BREAK_FALLBACK;
  const breakLabel = (meta && meta.break_label) || '此前三项口径 / 此后四项含量能';
  const asof = today.date || (emotion.asof || '');
  const caliber = '口径 v' + String(emotion.caliber_version || '?').replace(/^v/, '') + ' · ' + (emotion.caliber_revised || '');

  stamp.textContent = '';
  const b1 = el('b', null, asof ? asof.slice(0, 4) + '-' + md(asof) : '—');
  stamp.append(b1, document.createTextNode(' 收盘 · ' + caliber + ' · ' + (today.band || '—') + ' · 规则 stage ' + (today.stage || '—')));
  hint.textContent = '';

  // ------------------------------------------------------------ ① KPI 四格
  const kpi = el('div', 'thm-kpi');
  const score = num(today.score);
  // 恐慌侧新鲜度：`/api/panic` 的 trade_date 必须等于情绪侧数据日。不相等 = 该接口
  // 在非交易时段按设计「回落到库内最后一行」（mode=closed/source=store），不能用它当今日读数。
  const asofDate = String(today.date || '');
  const panicFresh = !!(panic && asofDate && String(panic.trade_date || '') === asofDate);
  const panicStale = !!(panic && !panicFresh);
  const panicVal = panicFresh ? num(panic.value) : null;
  const panicPrev = (prev && pdates[prev.date] ? num(pdates[prev.date].value) : null);
  const amt = panicFresh && panic.volume ? num(panic.volume.amount) : null;
  const amtPrev = panicFresh && panic.volume ? num(panic.volume.prev_day_amount) : null;

  function kpiCell(title, src, valueHtml, deltaHtml) {
    const box = el('div', 'thm-k');
    const t = el('div', 'thm-k-t');
    t.append(el('span', null, title));
    if (src) t.append(el('span', 'thm-src', src));
    const v = el('div', 'thm-k-v');
    v.append(valueHtml);
    const dd = el('div', 'thm-k-d');
    if (deltaHtml) dd.append(deltaHtml);
    box.append(t, v, dd);
    return box;
  }

  const bandInfo = bandOf(score);
  const v1 = el('b', null, fmt(score, 2));
  const v1s = el('span', null, '/100' + (bandInfo ? ' · ' + bandInfo.label : ''));
  const d1 = el('span');
  const dScore = fmtDelta(score, prev && prev.score, 2);
  if (dScore === null) {
    d1.append(document.createTextNode('前日：缺'));
  } else {
    const cls = num(score) >= num(prev.score) ? 'thm-up' : 'thm-down';
    const s = el('b', cls, dScore);
    d1.append(document.createTextNode('前日 ' + fmt(prev.score, 2) + ' · '), s, document.createTextNode(' 对比'));
  }
  kpi.append(kpiCell('情绪指数', '', (() => { const w = el('span'); w.append(v1, v1s); return w; })(), d1));

  const v2 = el('b', null, fmt(panicVal, 1));
  const v2s = el('span', null, '/100 · ' + (panicFresh ? ((panic && panic.state) || '缺') : '缺'));
  const d2 = el('span');
  if (panicErr) {
    d2.append(document.createTextNode('接口失败：' + String(panicErr.message || panicErr).slice(0, 40)));
  } else if (panicStale) {
    d2.append(
      document.createTextNode('接口回落到库内 '),
      el('b', 'thm-miss', md(panic.trade_date) + ' 行'),
      document.createTextNode('（' + (panic.mode || 'closed') + ' · ' + fmt(num(panic.value), 1) + '），非 ' + md(asofDate) + ' 读数 → 显示'),
      el('b', 'thm-miss', '缺')
    );
  } else if (panicPrev === null) {
    const lastDate = Object.keys(pdates).filter((k) => k < prev.date).sort().pop();
    d2.append(
      document.createTextNode('前日：'),
      el('span', 'thm-miss', '缺'),
      document.createTextNode('（' + md(prev.date) + ' 未落库' + (lastDate ? '，最近 ' + md(lastDate) + ' = ' + fmt(pdates[lastDate].value, 1) : '') + '）')
    );
  } else {
    const dd = fmtDelta(panicVal, panicPrev, 1);
    const cls = panicVal >= panicPrev ? 'thm-up' : 'thm-down';
    d2.append(document.createTextNode('前日 ' + fmt(panicPrev, 1) + ' · '), el('b', cls, dd), document.createTextNode(' 对比'));
  }
  kpi.append(kpiCell('恐慌广度', '', (() => { const w = el('span'); w.append(v2, v2s); return w; })(), d2));

  const up = num(today.up_cnt);
  const down = num(today.down_cnt);
  const v3 = el('b', null, up === null ? '缺' : String(Math.round(up)));
  const v3s = el('span', null, ' / ' + (down === null ? '缺' : String(Math.round(down))));
  const d3 = el('span');
  const prevUp = prev ? num(prev.up_cnt) : null;
  const prevDown = prev ? num(prev.down_cnt) : null;
  if (prevUp === null || prevDown === null) {
    d3.append(document.createTextNode('前日：缺'));
  } else {
    d3.append(
      document.createTextNode('前日 ' + Math.round(prevUp) + ' / ' + Math.round(prevDown) + ' · 上涨 '),
      el('b', prevUp !== null && up !== null && up < prevUp ? 'thm-down' : 'thm-up', (up !== null ? (up - prevUp >= 0 ? '+' : '') + Math.round(up - prevUp) : '缺')),
      document.createTextNode(' 家')
    );
  }
  kpi.append(kpiCell('上涨 / 下跌家数', '', (() => { const w = el('span'); w.append(v3, v3s); return w; })(), d3));

  const v4 = el('b', null, fmtAmt(amt));
  const v4s = el('span', null, panic && panic.volume && panic.volume.kind === 'actual' ? '收盘实际' : (panic && panic.volume && panic.volume.kind ? '盘中预估' : ''));
  const d4 = el('span');
  if (panicStale) {
    d4.append(document.createTextNode('接口回落到库内旧行，成交额显示'), el('b', 'thm-miss', '缺'));
  } else if (amt === null || amtPrev === null) {
    d4.append(document.createTextNode('前日成交额：缺'));
  } else {
    const r = amt / amtPrev - 1;
    d4.append(
      document.createTextNode('前日 ' + fmtAmt(amtPrev) + ' · '),
      el('b', r >= 0 ? 'thm-up' : 'thm-down', (r >= 0 ? '+' : '') + (r * 100).toFixed(1) + '%'),
      document.createTextNode('（量能比 ' + fmt(panic.volume.ratio, 3) + '× · 分位 ' + fmt(panic.volume.percentile, 1) + '%）')
    );
  }
  kpi.append(kpiCell('成交额', '', (() => { const w = el('span'); w.append(v4, v4s); return w; })(), d4));
  root.append(kpi);

  // ------------------------------------------------------------ ② 温度计（与「现在该做什么」同一行：横条右侧的留白正好放动作）
  const thermo = sec('情绪温度计', '0–100');
  thermo.title = '刻度＝档位边界（数字即阈值）：0 冰点 / 25 偏冷 / 40 中性 / 55 偏热 / 70 亢奋 / 100';
  const actRow = el('div', 'thm-act');
  actRow.append(thermo);
  const tbody = el('div', 'thm-thermo');
  const scaleWrap = el('div');
  scaleWrap.style.cssText = 'position:relative;padding-top:20px';
  const scale = el('div', 'thm-scale');
  BANDS.forEach((edge) => {
    if (edge[0] <= 0) return;
    const tick = el('div', 'thm-tick');
    tick.style.left = edge[0] + '%';
    scale.append(tick);
  });
  if (score !== null) {
    const ptr = el('div', 'thm-ptr');
    ptr.style.left = 'calc(' + Math.max(0, Math.min(100, score)) + '% - 1px)';
    const pv = el('div', 'thm-ptr-v');
    pv.textContent = fmt(score, 2);
    pv.style.left = Math.max(0, Math.min(100, score)) + '%';
    ptr.append(pv);
    scale.append(ptr);
  }
  scaleWrap.append(scale);
  const lab = el('div', 'thm-lab');
  lab.append(el('span', null, '0 冰点'), el('span', null, '25 偏冷'), el('span', null, '40 中性'), el('span', null, '55 偏热'), el('span', null, '70 亢奋'), el('span', null, '100'));
  scaleWrap.append(lab);
  tbody.append(scaleWrap);

  const foot = el('div', 'thm-thermo-foot');
  const band = el('div', 'thm-band ' + (bandInfo ? bandInfo.cls : 'mid'), bandInfo ? bandInfo.label : '缺');
  const nextEdge = bandInfo ? BANDS.filter((x) => x[0] > score).map((x) => x[0]).sort((a, b) => a - b)[0] : null;
  const say = el('div', 'thm-say');
  if (score === null) {
    say.append(el('b', null, '缺'), document.createTextNode('：情绪指数不可用'));
  } else {
    const gap = nextEdge === undefined || nextEdge === null ? null : nextEdge - score;
    say.append(
      el('b', null, fmt(score, 2)),
      document.createTextNode(' / 100 落'),
      el('b', null, bandInfo.label),
      document.createTextNode('档'),
      document.createTextNode(gap === null ? '（已在最高档）' : '，距上一档（' + nextEdge + '）差 ' + gap.toFixed(2) + ' 分'),
      document.createTextNode('；同日规则 stage = ' + (today.stage || '缺') +
        (today.stage_note ? '（' + String(today.stage_note).slice(0, 48) + (String(today.stage_note).length > 48 ? '…' : '') + '）' : ''))
    );
  }
  foot.append(band, say);
  tbody.append(foot);
  thermo.append(tbody);
  root.append(actRow);

  // ------------------------------------------------------------ ③ 盘面格
  const ztSeries = hist.map((r) => r.zt_total);
  const dtSeries = hist.map((r) => r.dt_total);
  const burstSeries = hist.map((r) => burstRate(r));
  const hSeries = hist.map((r) => r.height);
  const lbSeries = hist.map((r) => r.lb2plus);
  const resealSeries = hist.map((r) => r.reseal_rate);
  const upSeries = hist.map((r) => r.up_cnt);
  const scoreSeries = hist.map((r) => r.score);
  const histN = hist.length;

  const panicItems = {};
  if (panicFresh) {
    for (const it of ((panic && panic.items) || [])) panicItems[it.key] = it;
  }

  const gridBox = sec('今日盘面指标', '分位窗口各按口径');
  gridBox.title = '情绪侧分位：' + histN + ' 日窗口含当日 · 恐慌侧分位：250 日窗口（各自 owner 口径，不混用）';
  const grid = el('div', 'thm-grid');
  const promoBase = num(today.promotion_base);
  const promoRate = num(today.promotion_2b);
  const promoMin = num(emotion.min_promotion_sample) || 10;

  function numText(v, digits, suffix) {
    const n = num(v);
    return n === null ? '缺' : n.toFixed(digits) + (suffix || '');
  }

  function panicPct(key) {
    const it = panicItems[key];
    const v = it ? num(it.percentile) : null;
    return v === null ? null : v / 100;
  }

  // 与昨日比：变化值直接内联进小格（原来单开一张 8 行表，同一份数字印两遍）
  function deltaOf(cur, prevV, digits, suffix, scale) {
    const a = num(cur);
    const b = num(prevV);
    if (a === null || b === null) return null;
    const k = scale === undefined ? 1 : scale;
    const dg = digits === undefined ? 0 : digits;
    const sfx = suffix || '';
    const dv = (a - b) * k;
    return {
      text: (dv > 0 ? '+' : '') + dv.toFixed(dg) + sfx,
      cls: dv > 0 ? 'thm-up' : (dv < 0 ? 'thm-down' : ''),
      tip: '昨日 ' + (b * k).toFixed(dg) + sfx,
    };
  }

  const cells = [
    // 这一格原来重印了情绪指数 85.54（KPI 已有），改成只给 60 日分位
    { t: '情绪分位', v: pctRank(scoreSeries, score) === null ? '缺' : (pctRank(scoreSeries, score) * 100).toFixed(0) + '%', u: '', p: null, badge: histN + ' 日', note: '情绪指数 ' + fmt(score, 2) + ' 在本窗口的位置' },
    { t: '涨停家数', v: fmt(today.zt_total, 0), u: '家', p: pctRank(ztSeries, today.zt_total), d: deltaOf(today.zt_total, prev ? prev.zt_total : null, 0, ' 家') },
    { t: '跌停家数', v: fmt(today.dt_total, 0), u: '家', p: pctRank(dtSeries, today.dt_total), d: deltaOf(today.dt_total, prev ? prev.dt_total : null, 0, ' 家') },
    { t: '炸板率', v: fmtPct(burstRate(today)), u: '', p: pctRank(burstSeries, burstRate(today)), d: deltaOf(burstRate(today), prev ? burstRate(prev) : null, 1, 'pp', 100) },
    { t: '最高板', v: fmt(today.height, 0), u: '板', p: pctRank(hSeries, today.height), d: deltaOf(today.height, prev ? prev.height : null, 0, ' 板') },
    { t: '连板数（2 板+）', v: fmt(today.lb2plus, 0), u: '家', p: pctRank(lbSeries, today.lb2plus), d: deltaOf(today.lb2plus, prev ? prev.lb2plus : null, 0, ' 家') },
    { t: '封板率', v: fmt(today.reseal_rate, 1) + '%', u: '', p: pctRank(resealSeries, today.reseal_rate) },
    {
      t: '晋级率（2→3 板）',
      v: promoRate === null ? '缺' : fmtPct(promoRate),
      u: '',
      p: null,
      note: promoBase === null ? '无分母样本' : (promoBase < promoMin ? '样本不足：分母 ' + promoBase + ' 只 < ' + promoMin : '分母 ' + promoBase + ' 只'),
      warn: promoBase !== null && promoBase < promoMin,
    },
    // 恐慌侧分位由 /api/panic 直接给出（百分数单位，如 85.2）；这里统一折成 0–1 再展示
    { t: '跌停占比', v: numText(panicItems.limit_down ? panicItems.limit_down.value : null, 2, '%'), u: '', p: panicPct('limit_down'), base: PANIC_WINDOW },
    { t: '上涨占比', v: numText(panicItems.up_ratio ? panicItems.up_ratio.value : null, 2, '%'), u: '', p: panicPct('up_ratio'), base: PANIC_WINDOW },
    { t: '全A中位涨跌', v: numText(panicItems.median ? panicItems.median.value : null, 2, '%'), u: '', p: panicPct('median'), base: PANIC_WINDOW },
    { t: '量能（成交额/昨日）', v: numText(panicItems.amount ? panicItems.amount.value : null, 3, '×'), u: '', p: panicPct('amount'), base: PANIC_WINDOW },
  ];
  for (const c of cells) {
    const cell = el('div', 'thm-c');
    const head = el('div', 'thm-c-h');
    head.append(el('div', 'thm-c-t', c.t));
    // 分位长句收进 tooltip，主视图只留一个百分数角标
    const pp = el('div', 'thm-c-p');
    let pTip = '';
    if (c.badge) {
      pp.textContent = c.badge;
      pTip = c.note || '';
    } else if (c.p !== null && c.p !== undefined) {
      pp.textContent = (c.p * 100).toFixed(0) + '%';
      pTip = '分位 ' + (c.p * 100).toFixed(1) + '% · ' + (c.base || histN) + ' 日窗口' + (c.note ? ' · ' + c.note : '');
    } else if (c.warn) {
      pp.classList.add('thm-nodata');
      pp.textContent = '样本不足';
      pTip = c.note || '';
    } else {
      pp.classList.add('thm-nodata');
      pp.textContent = '分位缺';
      pTip = (c.note ? c.note + ' · ' : '') + '分位缺（样本 <' + PCT_MIN_SAMPLE + '）';
    }
    head.append(pp);
    cell.append(head);
    const row = el('div', 'thm-c-row');
    const vv = el('div', 'thm-c-v');
    vv.append(document.createTextNode(c.v));
    if (c.u) vv.append(el('small', null, c.u));
    row.append(vv);
    if (c.d) {
      const dd = el('div', 'thm-c-d ' + c.d.cls, c.d.text);
      dd.title = c.d.tip;
      row.append(dd);
    }
    cell.append(row);
    cell.title = [c.t, c.d ? '较昨日 ' + c.d.text + '（' + c.d.tip + '）' : '', pTip].filter(Boolean).join(' · ');
    grid.append(cell);
  }
  gridBox.append(grid);
  root.append(gridBox);

  // ------------------------------------------------------------ ③b 四维拆解（广度 / 接力 / 资金 / 位置）
  // 分数只在后端算（dims.py）：子项分位 → 方向统一为越高越热 → 维内等权、缺失跳过。
  // 四维之间不加权合成；情绪总分（上方 KPI）仍由 emotion 提供、本段不碰。
  const DIM_BAND_CLS = { 极冷: 'cold', 偏冷: 'cool', 中性: 'mid', 偏热: 'warm', 过热: 'hot' };
  const DIM_BAND_FILL = { cold: 'var(--accent)', cool: 'var(--dim)', mid: 'var(--fg)', warm: 'var(--warn)', hot: 'var(--up)' };
  const DIM_SAY = {
    breadth: { 极冷: '上涨面几乎消失', 偏冷: '赚钱面偏窄', 中性: '涨跌基本对半', 偏热: '赚钱面铺开', 过热: '普涨' },
    relay: { 极冷: '接力断了，没人愿意接', 偏冷: '连板生态偏弱', 中性: '接力一般', 偏热: '接力顺畅', 过热: '高度扩张' },
    capital: { 极冷: '主力资金净流出、缩量', 偏冷: '资金偏弱', 中性: '资金中性', 偏热: '资金有增量', 过热: '资金涌入' },
    position: { 极冷: '位置很低', 偏冷: '位置偏低', 中性: '中位', 偏热: '位置偏高', 过热: '高位' },
  };
  const DIM_HINT = {
    breadth: '上涨家数占比 / 涨停 / 跌停 / 全A中位',
    relay: '最高板 / 连板数 / 晋级率 / 炸板率',
    capital: '量能 / 主力资金(880008) / 龙虎榜 / 北向',
    position: '距 MA20 / MA60 / 250 日高（880008 全A）',
  };
  // 子项条用的短标签 + 小数位（原始值在后端已换算成展示单位）
  const DIM_ITEM_SHORT = {
    up_ratio: '上涨占比', zt_total: '涨停', dt_total: '跌停', median_pct: '全A中位',
    height: '最高板', lb2plus: '连板', promotion: '晋级率', burst: '炸板率',
    amount: '量能', main_ratio: '主力资金', dragon: '龙虎榜', northbound: '北向',
    dev20: 'MA20偏离', dev60: 'MA60偏离', gap250: '距250日高',
  };
  const DIM_ITEM_DIGITS = { zt_total: 0, dt_total: 0, height: 0, lb2plus: 0 };
  function itemValueText(it) {
    const raw = it.raw;
    if (raw === null || raw === undefined) return '缺';
    const dg = DIM_ITEM_DIGITS[it.key];
    return fmt(raw, dg === undefined ? 2 : dg) + (it.unit || '');
  }

  const dimsBox = sec('四维拆解', '');
  dimsBox.title = '各维独立 0–100、不加权合成；越高越热（分数不是百分比）';
  const dimsRow = el('div', 'thm-dims');
  if (!dims || !dims.dims || !dims.dims.length) {
    const msg = el('div', 'thm-dim');
    msg.style.gridColumn = '1 / -1';
    msg.append(el('div', 'thm-dim-h', '四维拆解取不到'));
    msg.append(el('div', 'thm-dim-n', dimsErr ? String(dimsErr.message || dimsErr).slice(0, 120)
      : ((dims && dims.reason) || '后端 /dims 无数据')));
    dimsRow.append(msg);
  } else {
    for (const dim of dims.dims) {
      const box = el('div', 'thm-dim');
      const head = el('div', 'thm-dim-h');
      head.append(el('b', null, dim.label), el('span', null, dim.n_used + '/' + dim.n_total + ' 项'));
      box.append(head);

      const vrow = el('div', 'thm-dim-v');
      if (dim.score === null || dim.score === undefined) {
        vrow.append(el('b', null, '缺'));
        const chip = el('div', 'thm-dim-band mid', '无读数');
        vrow.append(chip);
      } else {
        vrow.append(el('b', null, dim.score.toFixed(1)));
        const cls = DIM_BAND_CLS[dim.band] || 'mid';
        vrow.append(el('div', 'thm-dim-band ' + cls, dim.band));
      }
      box.append(vrow);

      const bar = el('div', 'thm-dim-bar');
      const fill = el('div', 'thm-dim-fill');
      const pctFill = dim.score === null || dim.score === undefined ? 0 : Math.max(0, Math.min(100, dim.score));
      fill.style.width = pctFill + '%';
      fill.style.background = dim.score === null ? 'transparent' : (DIM_BAND_FILL[DIM_BAND_CLS[dim.band]] || 'var(--fg)');
      bar.append(fill);
      box.append(bar);

      // 一句说明（「赚钱面铺开」这类）不占版面，收进悬停提示；资金维的 5 日对比是独有读数，留着
      const line = el('div', 'thm-dim-n');
      if (dim.score === null || dim.score === undefined) {
        const why = dim.note || (dim.missing && dim.missing[0] && dim.missing[0].why) || '无子项参与';
        line.textContent = /^缺/.test(why) ? why : '缺：' + why;
        line.title = (dim.missing && dim.missing[0] && dim.missing[0].why) || why;
        box.append(line);
      } else {
        const say = (DIM_SAY[dim.key] || {})[dim.band] || '';
        const extra = (DIM_HINT[dim.key] || '')
          + (dim.n_used < dim.n_total ? ' · ' + dim.missing.map((m) => m.label + '缺').join('/') : '');
        box.title = (say ? say + ' · ' : '') + extra;
        if (dim.flow_compare) {
          line.textContent = dim.flow_compare;
          line.title = (say ? say + ' · ' : '') + extra;
          box.append(line);
        }
      }

      // 子项条：每项原始值 + 分位（缺项也列出来标「缺」，不让它凭空消失）
      const its = Array.isArray(dim.items) ? dim.items : [];
      // 广度 / 接力的子项与「今日盘面指标」逐项重复（同一批数字印两遍），不再列；
      // 资金 / 位置的子项（主力资金 / 龙虎榜 / 北向 / MA 偏离 / 距 250 日高）是页面唯一读数，保留。
      if (its.length && (dim.key === 'capital' || dim.key === 'position')) {
        const strip = el('div', 'thm-dim-items');
        its.forEach((it) => {
          const one = el('div', 'thm-dim-it' + (it.used ? '' : ' miss'));
          one.append(el('s', null, DIM_ITEM_SHORT[it.key] || it.label));
          one.append(el('i', null, itemValueText(it)));
          // 分位槽：四维共用一个样式——有分位就显示百分数，没有就标「无分位」
          //（资金维度的 250 日历史分位从后端 percentile 来，2026-11-06 起不再只有单点读数）
          if (it.percentile !== null && it.percentile !== undefined) {
            // 序列陈旧时后端给 stale=true：分位照常显示，但标「参考」且不计入该维分数
            one.append(el('em', null, Math.round(it.percentile * 100) + '%' + (it.stale ? '·参考' : '')));
          } else {
            one.append(el('em', null, '无分位'));
          }
          one.title = [it.label, itemValueText(it),
            it.main_net_yi !== null && it.main_net_yi !== undefined ? ('净额 ' + fmt(it.main_net_yi, 2) + ' 亿') : '',
            it.percentile === null || it.percentile === undefined ? '' : ('分位 ' + (it.percentile * 100).toFixed(1) + '%'),
            it.base ? (it.base + ' 日基') : '', it.asof ? ('数据日 ' + it.asof) : '',
            it.t_plus_1 ? 'T+1' : '', it.why || ''].filter(Boolean).join(' · ');
          strip.append(one);
        });
        box.append(strip);
      }
      dimsRow.append(box);
    }
  }
  dimsBox.append(dimsRow);
  root.append(dimsBox);

  // ④ 「今日 vs 昨日」整块表已删：它的今日/昨日两列与 KPI、盘面格完全重复，
  //   唯一新增的「变化」列已内联进盘面格（见 cells 里的 d 字段），不再单开一行。

  const dec = decide(score, panicVal);
  const doBox = sec('现在该做什么', '展示用 · 未回测');
  const doRow = el('div', 'thm-do');
  const doV = el('div', 'thm-do-v ' + dec.key, dec.label);
  const doWhy = el('div', 'thm-do-why');
  doWhy.append(el('b', null, '依据：'), document.createTextNode(dec.why + '。'));
  if (score !== null && panicVal !== null) {
    const both = (score < 25 && panicVal < 25) ? '两个口径同日都落冰点区，方向一致（不是一冷一热的分歧）。'
      : (score >= 55 && panicVal >= 55 ? '两个口径同日都偏热，方向一致。' : '两个口径不同档，属分歧日，按较弱的那一侧执行。');
    doWhy.append(document.createTextNode(' ' + both));
  }
  if (panicErr) doWhy.append(document.createTextNode('（恐慌广度接口失败，判定只用了情绪指数）'));
  doRow.append(doV, doWhy);
  doBox.append(doRow);
  // 5 条判定规则不再铺在页面上（三行长注把版面撑开），收进悬停提示
  doBox.title = '判定（写死在页面）：① 情绪<25 且 恐慌<25 → 等信号；② 情绪<25 → 不加仓；'
    + '③ 恐慌≥70 → 不加仓；④ 25≤情绪<55 → 做结构；⑤ 情绪≥55 → 做结构（持股为主）。'
    + '只有三种动作：不加仓 / 做结构 / 等信号。';
  actRow.append(doBox);

  // ------------------------------------------------------------ ⑤ 趋势图 + ⑥ 预警（并排）
  const two2 = el('div', 'thm-two');
  const chartBox = sec('近 ' + histN + ' 个交易日', '');
  // 图例挪到图上方，只留短标签；轴向说明收进悬停
  const legend = el('div', 'thm-legend');
  legend.append(
    (() => { const s = el('span'); const i = el('i'); i.style.borderTopColor = 'var(--accent)'; s.append(i, el('b', null, '情绪指数')); s.title = '情绪指数 · 左轴 0–100，越高越热'; return s; })(),
    (() => { const s = el('span'); const i = el('i'); i.style.borderTopColor = 'var(--warn)'; i.style.borderTopStyle = 'dashed'; s.append(i, el('b', null, '恐慌广度')); s.title = '恐慌广度 · 左轴 0–100，同向：越高越热、低值=恐慌'; return s; })(),
    (() => { const s = el('span'); const i = el('span', 'thm-lg-b'); i.style.background = 'var(--dim)'; i.style.opacity = '0.5'; s.append(i, el('b', null, '上涨家数')); s.title = '上涨家数 · 下方柱，右轴 0–' + (upSeries.length ? Math.max.apply(null, upSeries.map((x) => num(x) || 0)) : 0) + ' 家'; return s; })(),
    (() => { const s = el('span'); const i = el('span', 'thm-lg-b thm-lg-flow'); s.append(i, el('b', null, '主力占成交')); s.title = '主力资金（880008 占成交 %）· 背景柱：正 = 净流入，负 = 净流出'; return s; })()
  );
  chartBox.append(legend);
  const chartHost = el('div', 'thm-chart-box');
  chartBox.append(chartHost);
  two2.append(chartBox);
  // 右列：预警区在上、信号→动作在下，两块堆成一列，不再各占一整行
  const rightCol = el('div', 'thm-right');

  const alerts = sec('预警区', '按今日读数逐条判');
  const alertList = el('div', 'thm-alerts');
  function alert(kind, tag, text) {
    const row = el('div', 'thm-a ' + kind);
    row.append(el('em', null, tag), el('span', null, text));
    alertList.append(row);
  }
  if (score !== null && score < 25) {
    alert('alert', '档位', '情绪 ' + fmt(score, 2) + ' 冰点档：58 日分位 ' +
      (pctRank(scoreSeries, score) === null ? '缺' : (pctRank(scoreSeries, score) * 100).toFixed(0) + '%') +
      '，距上一档差 ' + (nextEdge === null || nextEdge === undefined ? '—' : (nextEdge - score).toFixed(2)) + ' 分');
  }
  const dtv = num(today.dt_total);
  const ztv = num(today.zt_total);
  const br = burstRate(today);
  if ((dtv !== null && ztv !== null && dtv > ztv) || (br !== null && br > 0.2)) {
    const parts = [];
    if (dtv !== null && ztv !== null && dtv > ztv) parts.push('跌停 ' + dtv + ' > 涨停 ' + ztv + '（因子4 −10）');
    if (br !== null && br > 0.2) parts.push('炸板率 ' + (br * 100).toFixed(2) + '%（>20%，因子3 ' + (20 - br * 100).toFixed(2) + '）');
    alert('warn', '因子', parts.join('；'));
  }
  if (promoBase !== null && promoBase < promoMin) {
    alert('info', '样本', '晋级率 ' + (promoRate === null ? '缺' : fmtPct(promoRate)) + ' 分母仅 ' + promoBase + ' 只（<' + promoMin + '）→ 不给分');
  }
  alert('alert', '口径', '恐慌 ' + md(breakDate) + ' 起四项（含量能），左段三项值与今日不可直接比');
  if (meta && meta.store && meta.store.last && prev && meta.store.last < prev.date) {
    const gapDays = hist.filter((r) => r.date > meta.store.last && r.date <= prev.date).length;
    alert('alert', '数据', '恐慌序列库最新 ' + md(meta.store.last) + '，' + gapDays + ' 个交易日未落库 → 昨日恐慌标缺（不补值）');
  }
  if (panicStale) {
    alert('alert', '数据', '/api/panic 现回落到库内 ' + md(panic.trade_date) + ' 旧行（' + (panic.mode || 'closed') +
      '）→ 恐慌/成交额/四项格/四维里的量能均标缺，不拿旧行充今日');
  }
  // 两融已移出资金维度（2026-10-30：逐票数据、无市场级接口，300 只聚合 2.6 分钟不抵成本）
  if (meta && !meta.ok) {
    alert('warn', '数据', '口径元信息不可读：断点用常量 ' + breakDate + '，行数标缺');
  }
  alert('info', '核对', '上涨家数两处：emotion ' + (up === null ? '缺' : Math.round(up)) + ' / panic ' +
    (panicItems.up_ratio && num(panicItems.up_ratio.count) !== null ? Math.round(num(panicItems.up_ratio.count)) : '缺') +
    (up !== null && panicItems.up_ratio && num(panicItems.up_ratio.count) === up ? '（一致）' : (panicFresh ? '（不一致，需查源）' : '')));
  alerts.append(alertList);
  rightCol.append(alerts);
  two2.append(rightCol);

  // ------------------------------------------------------------ ⑧ 信号 → 动作
  const sigBox = sec('信号 → 动作', '胜率 / 次数写「样本不足（' + histN + ' 日）」，不编数字');
  const sig = el('table', 'thm-sig');
  const sHead = el('thead');
  const sHtr = el('tr');
  ['触发条件', '今日', '该做什么'].forEach((t) => sHtr.append(el('th', null, t)));
  sHead.append(sHtr);
  sig.append(sHead);
  const sBody = el('tbody');
  const conds = [
    { c: '情绪 <15 且 恐慌 <15', hit: score !== null && panicVal !== null && score < 15 && panicVal < 15, a: '等信号（不出手）' },
    { c: '跌停 > 涨停', hit: dtv !== null && ztv !== null && dtv > ztv, a: '不加仓' },
    { c: '炸板率 >35%', hit: br !== null && br > 0.35, a: '不追高，等封板率回升' },
    { c: '恐慌 <10 且 量能分位 >60', hit: panicVal !== null && panicVal < 10 && num(panicItems.amount && panicItems.amount.percentile) !== null && num(panicItems.amount.percentile) > 60, a: '等反转确认' },
    { c: '情绪 ≥70 且 恐慌 ≥70', hit: score !== null && panicVal !== null && score >= 70 && panicVal >= 70, a: '过热，减仓 / 不接力' },
  ];
  for (const item of conds) {
    const tr = el('tr');
    tr.append(el('td', null, item.c));
    const tdHit = el('td', item.hit ? 'thm-trig' : 'thm-notrig', item.hit ? '触发' : '未触发');
    tr.append(tdHit);
    tr.append(el('td', null, item.a));
    // 「历史胜率 / 次数」全是「样本不足」，不再单独占一列，收进行悬停
    tr.title = item.c + ' · 历史胜率 / 次数：样本不足（' + histN + ' 日），不编数字';
    sBody.append(tr);
  }
  sig.append(sBody);
  sigBox.append(sig);

  // 信号→动作接在预警区下方，同属右列（不再单独占一行）
  rightCol.append(sigBox);
  root.append(two2);

  // 数字来源不再单独占一行，收进顶栏日期的悬停提示
  stamp.title = '数字来源：emotion/payload 情绪+盘面 · api/panic 恐慌/成交额/量能 · thermometer/meta 断点与 '
    + (meta && meta.ok ? meta.store.rows + ' 行' : '缺')
    + ' · thermometer/dims 四维（sentiment + 880008 全A + L2 主力资金 250 日序列 + 龙虎榜，后端算）';

  // ------------------------------------------------------------ 画图
  if (calm) calm();
  return drawChart(chartHost, {
    hist, pdates, breakDate, breakLabel,
    flow: (dims && dims.flow_series) || [],
  });
}
