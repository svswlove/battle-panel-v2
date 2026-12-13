// 盘中卡 · 冰点监控（从 frontend.js 拆出）

import { esc, num, pct, clsIt as cls, dShort } from './format.js';

// 旧端 4565：状态 → 色档
export const PANIC_CLS = { '极冰': 'ice', '冰点': 'cold', '正常': 'normal', '乐观': 'warm', '过热': 'hot' };
// 旧端 4566 口径（**禁改**）：两线同轴 0–100，方向统一为「低值 = 恐慌」
const ICE_THRESHOLD = 10;
// 冰点档上界（10–25 冰点、<10 极冰，与后端 state_of 同阈值）；当日视图的「距冰点」用它。
const ICE_COLD_MAX = 25;
// 冰点图视图（2026-11-18，标注 N20261118-184104-9「点击切换为当日的冰点情况」）：
//   trend = 近 60 日趋势（原样）；today = 当日快照。数据本身是日频（panic_breadth.json 一日一行），
//   当日没有分时恐慌序列落盘 —— 所以这里给的是**当日快照**（四项读数 + 分位 + 距离/最近冰点日），
//   不画假分时曲线。点击图区切换，选择记在 localStorage。
const PANIC_VIEW_KEY = 'it_panic_view';
let PANIC_VIEW = 'trend';
try { if (localStorage.getItem(PANIC_VIEW_KEY) === 'today') PANIC_VIEW = 'today'; } catch (e) { /* 无存储按趋势 */ }
// YYYYMMDD → YYYY-MM-DD（当日视图用；bindPanicCursor 里那份是函数内局部，不复用）
const fmtDate8 = (s) => { const t = String(s || ''); return t.length === 8 ? t.slice(0, 4) + '-' + t.slice(4, 6) + '-' + t.slice(6, 8) : t; };
//: 恐慌图展示的交易日窗口（2026-10-30 主人：全A 叠上后 120 根太密，改 60 根试试）。
//: 数据源仍给 120 根，只截尾巴——回看窗口只改这一个数。
const PANIC_DAYS = 60;

// ---------------------------------------------------------------- 冰点卡图表（旧端 4601 _panicChart）
//
// 口径（2026-10-23 主人定，**禁改**）：两条线同轴 0–100、方向统一「低值 = 恐慌」。
// 跌停家数分位原值是「高值恐慌」，画线取 100 − q 反向；不反向的后果是双恐慌共振日
// 被画成一条在底一条在顶的假背离（实测 1238 个交易日里 28.8% 会误读）。
// 禁加均线/平滑、禁加温度或新情绪指数、禁加仓位/抄底建议。
function panicChart(p, allA) {
  const pts = (p.series || []).filter((x) => x && x.value != null).slice(-PANIC_DAYS);
  if (pts.length < 2) return '<p class="it-muted">趋势序列不足（需 ≥2 个交易日）</p>';
  const W = 600; const H = 150; const L = 40; const R = 26; const T = 10; const B = 20;  // 与 PC_GEO 同源
  const iw = W - L - R; const ih = H - T - B; const n = pts.length;
  const X = (i) => L + iw * i / (n - 1);
  const Y = (v) => T + ih * (1 - Math.max(0, Math.min(100, Number(v))) / 100);
  const LDC = (x) => (x.q_limit_down_count == null ? null : 100 - x.q_limit_down_count);
  // 2026-10-31（主人标注 63「没有涨停数据」）：涨停家数分位线与读数一并加过；
  //   2026-11-01（主人标注 66「涨停的折线不用画进来，太乱了」）：**整条折线移除**
  //   （连同只被它用到的 lineSeg），只在浮层读数里保留「涨停/跌停家数」文字对比。
  const line = (valFn) => pts.map((pt, i) => {
    const v = valFn(pt);
    return (i ? 'L' : 'M') + X(i).toFixed(1) + ' ' + (v == null ? Y(0) : Y(v)).toFixed(1);
  }).join(' ');
  const tick = (v) => '<text x="' + (L - 5) + '" y="' + (Y(v) + 3.5).toFixed(1)
    + '" text-anchor="end" font-size="9" fill="var(--dim)">' + v + '</text>';
  const gridY = (v) => '<line x1="' + L + '" y1="' + Y(v).toFixed(1) + '" x2="' + (W - R) + '" y2="'
    + Y(v).toFixed(1) + '" stroke="var(--dim)" stroke-opacity="0.16" stroke-width="1"/>';
  const ref = (v) => '<line x1="' + L + '" y1="' + Y(v).toFixed(1) + '" x2="' + (W - R) + '" y2="'
    + Y(v).toFixed(1) + '" stroke="var(--dim)" stroke-opacity="0.5" stroke-dasharray="3 3" stroke-width="1"/>'
    + '<text x="' + (W - R + 5) + '" y="' + (Y(v) + 3.5).toFixed(1) + '" font-size="9" fill="var(--dim)">' + v + '</text>';
  const last = pts[pts.length - 1];
  const lastLdc = LDC(last);
  const dateLab = '<text x="' + L + '" y="' + (H - 5) + '" font-size="9" fill="var(--dim)">'
    + esc(dShort(pts[0].date)) + '</text>'
    + '<text x="' + (W - R) + '" y="' + (H - 5) + '" text-anchor="end" font-size="9" fill="var(--dim)">'
    + esc(dShort(last.date)) + '</text>';
  const iceDots = pts.map((pt, i) => (pt.value < ICE_THRESHOLD)
    ? '<circle cx="' + X(i).toFixed(1) + '" cy="' + Y(pt.value).toFixed(1)
      + '" r="2.2" fill="var(--danger)"><title>' + esc(pt.date) + ' 恐慌广度 ' + num(pt.value, 2)
      + '（极冰）</title></circle>'
    : '').join('');
  // 2026-10-30（主人标注 58）：恐慌图背后叠全A 880008 日涨跌——浅色折线 + 线下的淡色面积。
  //   轴不同量纲：全A 涨跌幅（±M%）走单独的映射 Y2，只占图高、不碰 0–100 主轴刻度；
  //   缺失日断开不连线（不插值、不拿 0 填）。数据口 = /api/p/intraday/index-series（eltdx 日 K）。
  const amap = Object.create(null);
  for (const row of ((allA && allA.rows) || [])) {
    if (row && row.date && row.pct != null) amap[String(row.date)] = Number(row.pct);
  }
  const pctsRaw = pts.map((pt) => (amap[String(pt.date)] == null ? null : amap[String(pt.date)]));
  // 2026-11-19（主人抓的视觉 bug）：面积必须画**累计涨跌**（相对窗口首日），不能画逐日涨跌幅——
  //   11-16 −2.33%、11-17 −1.52%、11-18 −1.08%，天天在跌但跌幅在收窄，逐日线是往上爬的，
  //   看上去像在涨。累计后形状才是「这几天一共跌了多少」。缺日不进累计（不拿 0 填）。
  let cumPct = 0;
  const pcts = pctsRaw.map((p) => {
    if (p == null) return null;
    cumPct = (1 + cumPct / 100) * (1 + p / 100) * 100 - 100;
    return Math.round(cumPct * 100) / 100;
  });
  const vals = pcts.filter((v) => v != null);
  let allALayer = '';
  if (vals.length >= 2) {
    const M = Math.max(2, Math.ceil(Math.max.apply(null, vals.map((v) => Math.abs(v)))));
    const Y2 = (pct) => T + ih * (1 - (pct + M) / (2 * M));
    const idxs = [];
    pcts.forEach((v, i) => { if (v != null) idxs.push(i); });
    const i0 = idxs[0]; const i1 = idxs[idxs.length - 1];
    const baseY = T + ih;
    const area = pcts.map((pct, i) => (pct == null ? '' : (i === i0 ? 'M' : 'L') + X(i).toFixed(1) + ' ' + Y2(pct).toFixed(1))).join(' ')
      + ' L ' + X(i1).toFixed(1) + ' ' + baseY.toFixed(1) + ' L ' + X(i0).toFixed(1) + ' ' + baseY.toFixed(1) + ' Z';
    const lastPct = vals[vals.length - 1];
    const tone = lastPct >= 0 ? 'var(--up)' : 'var(--down)';
    // 2026-11-05（标注 70）：主人不要那条全A 虚线（看不清涨跌），只留线下面积；
    //   面积改成竖向渐变（顶部浓→底部透明），颜色按最后一日涨跌取 up/down，一眼能看出红绿。
    const gid = 'it-allA-grad';
    allALayer = '<defs><linearGradient id="' + gid + '" x1="0" y1="0" x2="0" y2="1">'
      + '<stop offset="0" stop-color="' + tone + '" stop-opacity="0.34"/>'
      + '<stop offset="0.55" stop-color="' + tone + '" stop-opacity="0.14"/>'
      + '<stop offset="1" stop-color="' + tone + '" stop-opacity="0.02"/>'
      + '</linearGradient></defs>'
      + '<path d="' + area + '" fill="url(#' + gid + ')" stroke="none"/>'
      + '<line x1="' + L + '" y1="' + Y2(0).toFixed(1) + '" x2="' + (W - R) + '" y2="' + Y2(0).toFixed(1)
      + '" stroke="var(--fg)" stroke-opacity="0.12" stroke-width="1" stroke-dasharray="2 4"/>';
  }
  return '<div class="it-pc-wrap"><svg class="it-pchart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="恐慌广度与跌停家数分位（已反向）近 '
    + n + ' 个交易日趋势（单轴 0–100，低值=恐慌），叠全A 880008 日涨跌幅"'
    + '>'
    + gridY(0) + gridY(50) + gridY(100) + tick(0) + tick(50) + tick(100)
    + ref(10) + ref(90) + dateLab
    + allALayer
    + '<path d="' + line(LDC) + '" fill="none" stroke="var(--accent)" stroke-opacity="0.9" stroke-width="1.2"/>'
    + '<path d="' + line((x) => x.value) + '" fill="none" stroke="var(--dim)" stroke-width="1.7"/>'
    + iceDots
    + (lastLdc != null
      ? '<circle cx="' + X(n - 1).toFixed(1) + '" cy="' + Y(lastLdc).toFixed(1)
        + '" r="2.4" fill="var(--accent)"><title>' + esc(last.date) + ' 跌停家数分位 '
        + num(last.q_limit_down_count, 1) + '（反向画为 ' + num(lastLdc, 1) + '）</title></circle>'
      : '')
    + '<circle cx="' + X(n - 1).toFixed(1) + '" cy="' + Y(last.value).toFixed(1)
    + '" r="2.6" fill="var(--dim)"><title>' + esc(last.date) + ' 恐慌广度 ' + num(last.value, 2)
    + '</title></circle>'
    // 光标虚线 + 三个点位（默认隐藏，mousemove 时显示，见 bindPanicCursor）
    + '<g class="it-pc-cur" style="display:none">'
    + '<line x1="0" y1="' + T + '" x2="0" y2="' + (T + ih) + '" stroke="var(--fg)" stroke-opacity="0.5" stroke-width="1" stroke-dasharray="3 3"/>'
    + '<circle r="3.2" fill="var(--dim)" stroke="var(--card)" stroke-width="1"/>'
    + '<circle r="2.8" fill="var(--accent)"/>'
    + '<circle r="3" fill="var(--up)"/>'
    + '</g>'
    + '</svg><div class="it-pc-tip" hidden></div></div>';
}

// 视图切换本体（2026-11-18）：只换图区那块 DOM，不重绘整卡（不依赖 mount 内部的 render）。
function togglePanicView(host, p, allA, br) {
  PANIC_VIEW = (PANIC_VIEW === 'today') ? 'trend' : 'today';
  try { localStorage.setItem(PANIC_VIEW_KEY, PANIC_VIEW); } catch (e) { /* 存不住也不影响本次切换 */ }
  try {
    const box = host && host.querySelector('.it-pchart-box');
    if (!box) return;
    const holder = document.createElement('div');
    holder.innerHTML = (p && p.ok) ? panicBoxHtml(p, allA) : '';
    const next = holder.firstElementChild;
    if (next) { box.replaceWith(next); bindPanicCursor(host, p, allA, br); }
  } catch (e) {
    // 切视图失败不拖垮卡片：原图保持不动，错误只上控制台（不静默）
    try { console.error('[intraday] panic view toggle failed', e); } catch (_) { /* 无 console */ }
  }
}

// 恐慌图光标（2026-10-30 主人：加一条光标虚线，随光标在时间轴上显示日期与涨幅）。
//   mousemove → 吸附到最近的交易日，竖虚线 + 三个点位（恐慌/跌停分位/全A）+ 左上浮层读数。
//   几何与 panicChart 一致（viewBox 600×150，L40 R26 T10 B20）；内容重绘后靠 dataset 标记重绑。
//   2026-10-30 主人收口：卡片只留三项——全A 涨幅、涨跌停家数对比、上涨下跌家数对比。
// ---------------------------------------------------------------- 冰点卡·当日图悬停读数
// 2026-11-19（主人）：「也像日线一样加上悬停可以查看当时的情况」。
//   趋势图（日线）早就有光标卡；当日图按分钟点做同一件事：竖线 + 圆点 + 读数卡。
//   命中按**交易分钟**距离算（午休压缩后 11:30 与 13:00 同 x，按钟表时间算会偏移）。
function bindTodayCursor(host, p) {
  const box = host && host.querySelector('.it-pday');
  const wrap = box && box.querySelector('.it-pd-wrap');
  const svg = wrap && wrap.querySelector('svg.it-pdchart');
  const tip = wrap && wrap.querySelector('.it-pc-tip');
  const g = svg && svg.querySelector('.it-pd-cur');
  if (!svg || !tip || !g || svg.dataset.tcur === '1') return;
  const pts = ((p && p.intraday_series) || []).filter((x) => x && x.t).slice()
    .sort((a, b) => String(a.t).localeCompare(String(b.t)));
  if (!pts.length) return;
  svg.dataset.tcur = '1';
  const W = 600; const H = 150; const L = 34; const R = 40; const T = 10; const B = 20;
  const iw = W - L - R; const ih = H - T - B;
  const hm2m = (t) => { const a = String(t).split(':'); return (+a[0]) * 60 + (+a[1]); };
  const tmin = (t) => {
    const m = hm2m(t);
    if (m <= 690) return Math.max(0, m - 570);
    if (m >= 780) return 120 + (m - 780);
    return 120;
  };
  const X = (t) => L + iw * Math.max(0, Math.min(1, tmin(t) / 240));
  const Y = (v) => T + ih * (1 - Math.max(0, Math.min(100, Number(v))) / 100);
  const vline = g.querySelector('line');
  const dot = g.querySelector('circle');
  const move = (ev) => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const vbX = (ev.clientX - rect.left) * (W / rect.width);
    if (vbX < L - 6 || vbX > W - R + 6) { g.style.display = 'none'; tip.hidden = true; return; }
    const tm = (vbX - L) / iw * 240;
    let best = pts[0]; let bestD = Infinity;
    pts.forEach((x) => { const d = Math.abs(tmin(x.t) - tm); if (d < bestD) { bestD = d; best = x; } });
    const x = X(best.t); const xf = x.toFixed(1);
    g.style.display = '';
    vline.setAttribute('x1', xf); vline.setAttribute('x2', xf);
    if (dot) {
      if (best.value == null) { dot.style.display = 'none'; } else {
        dot.style.display = '';
        dot.setAttribute('cx', xf); dot.setAttribute('cy', Y(best.value).toFixed(1));
      }
    }
    const med = best.median_pct;
    tip.innerHTML = '<b>' + esc(best.t) + '</b>'
      + '<span>恐慌 <b>' + num(best.value, 1) + '</b>'
      + (best.state ? ' · ' + esc(best.state) : '') + '</span>'
      + '<span>跌停 <b>' + (best.limit_down == null ? '—' : num(best.limit_down, 0) + ' 家') + '</b>'
      + ' · 占比 ' + (best.limit_down_pct == null ? '—' : num(best.limit_down_pct, 3) + '%') + '</span>'
      + '<span>上涨 ' + (best.up_pct == null ? '—' : num(best.up_pct, 2) + '%')
      + ' · 全A中位 <b style="color:var(' + (med == null ? '--dim' : (med >= 0 ? '--up' : '--down')) + ')">'
      + (med == null ? '—' : (med >= 0 ? '+' : '') + num(med, 2) + '%') + '</b></span>';
    tip.hidden = false;
    tip.style.left = Math.max(110, Math.min(rect.width - 110, rect.width * (x / W))) + 'px';
  };
  svg.addEventListener('mousemove', move);
  svg.addEventListener('mouseleave', () => { g.style.display = 'none'; tip.hidden = true; });
}

export function bindPanicCursor(host, p, allA, br) {
  // 当日图也要悬停读数（2026-11-19 主人）：两种视图都从本函数入口接，先绑这个再走趋势那套。
  bindTodayCursor(host, p);
  // 视图切换（2026-11-18）：点图区在「近 60 日趋势」↔「当日冰点情况」之间切。
  //   绑在 .it-pchart-box 上（趋势/当日两种形态都有这个壳）；新节点用 dataset 去重，旧节点被替换后自然消失。
  const pBox = host && host.querySelector('.it-pchart-box');
  if (pBox && pBox.dataset.pvBound !== '1') {
    pBox.dataset.pvBound = '1';
    pBox.addEventListener('click', function () { togglePanicView(host, p, allA, br); });
  }
  const box = host && host.querySelector('.it-pc-wrap');
  const svg = box && box.querySelector('svg.it-pchart');
  const tip = box && box.querySelector('.it-pc-tip');
  const g = svg && svg.querySelector('.it-pc-cur');
  if (!svg || !tip || !g || svg.dataset.cur === '1') return;
  const pts = ((p && p.series) || []).filter((x) => x && x.value != null).slice(-PANIC_DAYS);
  if (pts.length < 2) return;
  svg.dataset.cur = '1';
  const n = pts.length;
  const W = 600; const H = 150; const L = 40; const R = 26; const T = 10; const B = 20;
  const iw = W - L - R; const ih = H - T - B;
  const X = (i) => L + iw * i / (n - 1);
  const Y = (v) => T + ih * (1 - Math.max(0, Math.min(100, Number(v))) / 100);
  const amap = Object.create(null);
  for (const row of ((allA && allA.rows) || [])) {
    if (row && row.date) amap[String(row.date)] = row;
  }
  const pcts = pts.map((pt) => (amap[String(pt.date)] && amap[String(pt.date)].pct != null
    ? Number(amap[String(pt.date)].pct) : null)).filter((v) => v != null);
  let Y2 = null;
  if (pcts.length >= 2) {
    const M = Math.max(2, Math.ceil(Math.max.apply(null, pcts.map((v) => Math.abs(v)))));
    Y2 = (v) => T + ih * (1 - (Number(v) + M) / (2 * M));
  }
  const vline = g.querySelector('line');
  const dots = g.querySelectorAll('circle');
  const d8 = (s) => { const t = String(s || ''); return t.length === 8 ? t.slice(0, 4) + '-' + t.slice(4, 6) + '-' + t.slice(6, 8) : t; };
  const move = (ev) => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const vbX = (ev.clientX - rect.left) * (W / rect.width);
    let i = Math.round((vbX - L) / iw * (n - 1));
    i = Math.max(0, Math.min(n - 1, i));
    const pt = pts[i];
    const row = amap[String(pt.date)] || null;
    const x = X(i);
    const xf = x.toFixed(1);
    g.style.display = '';
    vline.setAttribute('x1', xf); vline.setAttribute('x2', xf);
    if (dots[0]) { dots[0].setAttribute('cx', xf); dots[0].setAttribute('cy', Y(pt.value).toFixed(1)); }
    if (dots[1]) {
      if (pt.q_limit_down_count == null) { dots[1].style.display = 'none'; }
      else {
        dots[1].style.display = '';
        dots[1].setAttribute('cx', xf); dots[1].setAttribute('cy', Y(100 - pt.q_limit_down_count).toFixed(1));
      }
    }
    if (dots[2]) {
      if (!Y2 || !row || row.pct == null) { dots[2].style.display = 'none'; }
      else {
        dots[2].style.display = '';
        dots[2].setAttribute('cx', xf); dots[2].setAttribute('cy', Y2(row.pct).toFixed(1));
      }
    }
    const pctTxt = (row && row.pct != null)
      ? '<span>全A 880008 <b style="color:var(' + (row.pct >= 0 ? '--up' : '--down') + ')">'
        + (row.pct >= 0 ? '+' : '') + num(row.pct, 2) + '%</b></span>'
      : '<span style="opacity:.6">全A 无当日数据</span>';
    // 读数卡只留三项（主人 2026-10-30）：全A 涨幅 / 涨跌停家数对比 / 上涨下跌家数对比。
    //   涨停家数：优先序列行自带的 limit_up（2026-10-31 起历史行都有），退当日快照
    //   （/api/p/thermometer/breadth_880 的 today）；两边都没有才显示 —。
    const upN = pt.up == null ? null : Number(pt.up);
    const downN = pt.down == null ? null : Number(pt.down);
    const ldN = pt.limit_down == null ? null : Number(pt.limit_down);
    const luN = pt.limit_up != null ? Number(pt.limit_up)
      : ((br && br.today && String(br.today.date) === String(pt.date) && br.today.limit_up != null)
        ? Number(br.today.limit_up) : null);
    // 跌停 / 下跌取绿（主人 2026-10-30）；无数据的「—」不染色
    const green = (v) => (v == null ? '<b>—</b>' : '<b style="color:var(--down)">' + num(v, 0) + '</b>');
    tip.innerHTML = '<b>' + esc(d8(pt.date)) + '</b>'
      + pctTxt
      + '<span>涨停 <b>' + (luN == null ? '—' : num(luN, 0)) + '</b> / 跌停 ' + green(ldN) + '</span>'
      + '<span>上涨 <b>' + (upN == null ? '—' : num(upN, 0)) + '</b> / 下跌 ' + green(downN) + '</span>';
    tip.hidden = false;
    const px = rect.width * (x / W);
    tip.style.left = Math.max(122, Math.min(rect.width - 122, px)) + 'px';
  };
  svg.addEventListener('mousemove', move);
  svg.addEventListener('mouseleave', () => { g.style.display = 'none'; tip.hidden = true; });
}

// ---------------------------------------------------------------- 冰点卡：当前视图（趋势 / 当日快照）
//
// 图区外壳统一由本函数出（legend + 图/当日卡），点击切视图（2026-11-18 主人标注 N20261118-184104-9）：
//   ① 两块内容同源（/api/panic），不新增接口、不改任何分位口径；
//   ② 选择记忆在 localStorage（it_panic_view），刷新不丢；
//   ③ 当日视图只展示**已落盘的事实**：没有分时恐慌序列就不画分时（见字段注释）。
function panicTodayChart(p) {
  const pts = ((p.intraday_series || []).filter((x) => x && x.t)).slice()
    .sort((a, b) => String(a.t).localeCompare(String(b.t)));
  if (!pts.length) {
    const hint = p && p.mode === 'closed'
      ? '当前处于非连续交易时段（盘前/休市），开盘后按分钟累积当日恐慌走势（09:30–11:30 / 13:00–15:00）。'
      : '盘中按分钟记录恐慌走势（09:30–11:30 / 13:00–15:00），开盘推进或采样点就绪后自动呈现。';
    return '<div class="it-pday"><div class="it-pday-empty">当日走势暂无记录：' + hint + '</div></div>';
  }
  const valid = pts.filter((x) => x.value != null);
  const W = 600; const H = 150; const L = 34; const R = 40; const T = 10; const B = 20;
  const iw = W - L - R; const ih = H - T - B;
  const hm2m = (t) => { const a = String(t).split(':'); return (+a[0]) * 60 + (+a[1]); };
  // 2026-11-19（主人）：「不应该是把中间断开，而是把中间那一截取消掉」——
  //   X 轴按**交易分钟**排（共 240 分钟），午休 11:30–13:00 压成一点、不留白：
  //   11:30 与 13:00 落在同一 x，曲线自然接上；只有真缺档（如某分钟取数失败）才断。
  const tmin = (t) => {
    const m = hm2m(t);
    if (m <= 690) return Math.max(0, m - 570);          // 09:30–11:30 → 0..120
    if (m >= 780) return 120 + (m - 780);               // 13:00–15:00 → 120..240
    return 120;                                          // 11:30–13:00 压成一点
  };
  const X = (t) => L + iw * Math.max(0, Math.min(1, tmin(t) / 240));
  const Y = (v) => T + ih * (1 - Math.max(0, Math.min(100, Number(v))) / 100);
  const tick = (v) => '<text x="' + (L - 5) + '" y="' + (Y(v) + 3.5).toFixed(1)
    + '" text-anchor="end" font-size="9" fill="var(--dim)">' + v + '</text>';
  const gridY = (v) => '<line x1="' + L + '" y1="' + Y(v).toFixed(1) + '" x2="' + (W - R)
    + '" y2="' + Y(v).toFixed(1) + '" stroke="var(--dim)" stroke-opacity="0.16" stroke-width="1"/>';
  const ref = (v, color) => '<line x1="' + L + '" y1="' + Y(v).toFixed(1) + '" x2="' + (W - R)
    + '" y2="' + Y(v).toFixed(1) + '" stroke="' + color + '" stroke-opacity="0.55"'
    + ' stroke-dasharray="3 3" stroke-width="1"/>';
  // 折线：值非空的点才连，遇到 null 就断开（不用 0 或前值填补）
  let path = '';
  let pen = false;
  let prevMin = null;
  // 2026-11-19（主人抓的 bug）：午休 11:30–13:00 没有落点（采样闸只记连续竞价），
  //   若直接 11:30 连到 13:00，就会画出一条横跨午休的假直线（看着像恐慌值维持了 1.5 小时）。
  //   正常节奏是 1 分钟一点，相邻点间隔 > GAP_MIN 视为「中间真没数据」→ 断线重起（M），
  //   不插值、不拿前值补齐（与 null 同处理）。
  const GAP_MIN = 3;
  const dots = [];
  pts.forEach((x) => {
    if (x.value == null) { pen = false; prevMin = null; return; }
    const curMin = tmin(x.t);
    if (prevMin == null || curMin - prevMin > GAP_MIN) pen = false;
    prevMin = curMin;
    const px = X(x.t).toFixed(1); const py = Y(x.value).toFixed(1);
    path += (pen ? 'L' : 'M') + px + ' ' + py + ' ';
    pen = true;
    dots.push({ t: x.t, v: x.value, px: px, py: py });
  });
  const last = dots[dots.length - 1] || null;
  // 2026-11-19（主人）：「当日分时背后叠一条当日全A走势，作对比，不需要重新拉数据」。
  //   数据就在每个分时点自己身上——`median_pct`（全A中位涨跌 %）本来就是落点五字段之一，
  //   零新增取数、零新增接口。画法与趋势图的全A 层同语言（线下渐变面积 + 0 轴虚线，
  //   2026-11-05 标注 70 主人已明确不要那条全A 折线）。量纲不同 → 单独映射 Y2，
  //   只占图高、不碰左边 0–100 主轴刻度；缺值断开，不插值、不拿 0 填。
  const pcts = pts.map((x) => (x.median_pct == null ? null : Number(x.median_pct)));
  const pvals = pcts.filter((v) => v != null && isFinite(v));
  let allALayer = '';
  let allATxt = '—';
  let pctAxis = '';
  if (pvals.length >= 2) {
    // 2026-11-19（主人）：「还是要叠加，把实际走势图作为背景板，但可以将它拉高，
    //   不要挤在底下一小块」。→ 纵坐标不按 ±M 居中（那种画法 0% 在正中，曲线
    //   只在中间窄带摆，面积只能铺在下半），改成**当日极值自适应铺满全高**：
    //   最深跌幅贴底、最浅贴顶（上下各留 8% 余量），面积从曲线一直铺到图底，整幅当背板。
    const pmin0 = Math.min.apply(null, pvals);
    const pmax0 = Math.max.apply(null, pvals);
    const span0 = pmax0 - pmin0;
    const pad = span0 < 0.2 ? 0.1 : span0 * 0.08;
    const lo = pmin0 - pad; const hi = pmax0 + pad;
    const Y2 = (pct) => T + ih * (1 - (pct - lo) / (hi - lo));
    const baseY = T + ih;
    // 同样按连续段画（午休断开）：跨午休连成一片会把两个时段的形态混在一起
    const segs = [];
    let run = [];
    let prevM = null;
    pcts.forEach((v, i) => {
      const m = tmin(pts[i].t);
      const gap = prevM != null && m - prevM > GAP_MIN;
      prevM = m;
      if (v == null || gap) { if (run.length) segs.push(run); run = []; }
      if (v != null) run.push(i);
    });
    if (run.length) segs.push(run);
    let area = '';
    segs.forEach((seg) => {
      if (seg.length < 2) return;
      seg.forEach((i, k) => {
        area += (k === 0 ? 'M' : 'L') + X(pts[i].t).toFixed(1) + ' ' + Y2(pcts[i]).toFixed(1) + ' ';
      });
      const s0 = seg[0]; const s1 = seg[seg.length - 1];
      area += 'L ' + X(pts[s1].t).toFixed(1) + ' ' + baseY.toFixed(1)
        + ' L ' + X(pts[s0].t).toFixed(1) + ' ' + baseY.toFixed(1) + ' Z ';
    });
    if (area) {
      area += '';
      const lastPct = pvals[pvals.length - 1];
      const tone = lastPct >= 0 ? 'var(--up)' : 'var(--down)';
      const pmin = pmin0; const pmax = pmax0;
    // 2026-11-19（主人）：右边加全A 涨幅标尺——背景板的形状要有定量参照，
    //   否则只能看出「在跌」，看不出到底跌了多少。步长按当日跨度选（0.5 / 1 / 2）。
    const spanT = hi - lo;
    const stepT = spanT > 8 ? 2 : (spanT > 4 ? 1 : 0.5);
    for (let v = Math.ceil(lo / stepT) * stepT; v <= hi + 1e-9; v += stepT) {
      const vv = Math.round(v * 100) / 100;
      pctAxis += '<text x="' + (W - R + 5) + '" y="' + (Y2(vv) + 3.5).toFixed(1)
        + '" text-anchor="start" font-size="9" fill="var(--dim)">' + vv.toFixed(1) + '%</text>';
    }
      allATxt = (lastPct >= 0 ? '+' : '') + num(lastPct, 2) + '%'
        + '（区间 ' + num(pmin, 2) + ' ~ ' + num(pmax, 2) + '%）';
      allALayer = '<defs><linearGradient id="it-pd-alla" x1="0" y1="0" x2="0" y2="1">'
        + '<stop offset="0" stop-color="' + tone + '" stop-opacity="0.22"/>'
        + '<stop offset="0.6" stop-color="' + tone + '" stop-opacity="0.09"/>'
        + '<stop offset="1" stop-color="' + tone + '" stop-opacity="0.02"/>'
        + '</linearGradient></defs>'
        + '<path d="' + area + '" fill="url(#it-pd-alla)" stroke="none"/>'
        + (lo <= 0 && hi >= 0
          ? '<line x1="' + L + '" y1="' + Y2(0).toFixed(1) + '" x2="' + (W - R)
            + '" y2="' + Y2(0).toFixed(1) + '" stroke="var(--fg)" stroke-opacity="0.18"'
            + ' stroke-width="1" stroke-dasharray="2 4"/>'
          : '');
    }
  }
  const hi = valid.length ? valid.reduce((a, b) => (Number(b.value) > Number(a.value) ? b : a)) : null;
  const lo = valid.length ? valid.reduce((a, b) => (Number(b.value) < Number(a.value) ? b : a)) : null;
  const first = valid[0] || null;
  const xlab = '<text x="' + L + '" y="' + (H - 5)
    + '" text-anchor="start" font-size="9" fill="var(--dim)">09:30</text>'
    + '<text x="' + X('11:30').toFixed(1) + '" y="' + (H - 5)
    + '" text-anchor="middle" font-size="9" fill="var(--dim)">11:30/13:00</text>'
    + '<text x="' + (W - R) + '" y="' + (H - 5)
    + '" text-anchor="end" font-size="9" fill="var(--dim)">15:00</text>';
  const stCls = PANIC_CLS[p.state] || 'normal';
  const read = (x) => (x == null ? '—' : num(x.value, 1) + '（' + esc(String(x.t)) + '）');
  return '<div class="it-pday">'
    + '<div class="it-pday-h"><b>' + esc(fmtDate8(p.trade_date || '')) + '</b>'
    + '<span class="it-pb-state ' + stCls + '">' + esc(p.state || '—') + '</span>'
    + '<span class="it-pday-v">' + num(p.value, 1) + '</span>'
    + '<span class="it-pday-d">当日走势 ' + dots.length + ' 点</span></div>'
    + '<div class="it-pd-wrap"><svg class="it-pchart it-pdchart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="当日恐慌广度走势与当日全A中位（面积）——每分钟一点，低值=恐慌">'
    + allALayer
    + gridY(0) + gridY(50) + gridY(100) + tick(0) + tick(50) + tick(100)
    + ref(ICE_THRESHOLD, 'var(--danger)') + ref(ICE_COLD_MAX, 'var(--warn)') + ref(90, 'var(--dim)')
    + xlab
    + '<path d="' + path + '" fill="none" stroke="var(--dim)" stroke-width="1.7"/>'
    + (last ? '<circle cx="' + last.px + '" cy="' + last.py + '" r="2.8" fill="var(--danger)"><title>'
      + esc(last.t) + ' 恐慌 ' + num(last.v, 1) + '</title></circle>' : '')
    + pctAxis
    + '<g class="it-pd-cur" style="display:none">'
    + '<line x1="0" y1="' + T + '" x2="0" y2="' + (H - B)
    + '" stroke="var(--fg)" stroke-opacity="0.35" stroke-width="1" stroke-dasharray="3 3"/>'
    + '<circle cx="0" cy="0" r="3" fill="var(--fg)" stroke="var(--card)" stroke-width="1.2"/>'
    + '</g>'
    + '</svg><div class="it-pc-tip" hidden></div></div>'
    + '<div class="it-pday-foot">'
    + '开盘 ' + read(first) + ' ｜ 最高 ' + read(hi) + ' ｜ 最低 ' + read(lo)
    + ' ｜ 全A中位 ' + allATxt
    + ' ｜ 参考线：极冰 &lt;' + ICE_THRESHOLD + '、冰点 ' + ICE_COLD_MAX + '、过热 90'
    + '</div></div>';
}

function panicBoxHtml(p, allA) {
  if (PANIC_VIEW === 'today') {
    return '<div class="it-pchart-box is-today" title="点击切回近 60 个交易日的趋势图">'
      + '<div class="it-pchart-legend"><span class="it-lg"><i class="lg-panic"></i>当日恐慌走势</span>'
      + '<span>每分钟一点 · 低值=恐慌</span>'
      + '<span>极冰 &lt;' + ICE_THRESHOLD + ' · 冰点 ' + ICE_COLD_MAX + '</span>'
      + '<span>背景面积 = 全A中位涨跌（红涨绿跌）</span>'
      + '<span>点击切回趋势</span></div>'
      + panicTodayChart(p) + '</div>';
  }
  const allARow = (allA && allA.ok && allA.rows && allA.rows.length) ? allA.rows[allA.rows.length - 1] : null;
  const allAPct = (allARow && allARow.pct != null) ? Number(allARow.pct) : null;
  const nPts = Math.min((p.series || []).filter((x) => x && x.value != null).length, PANIC_DAYS);
  return '<div class="it-pchart-box" title="点击切换：当日的冰点情况">'
    + '<div class="it-pchart-legend"><span class="it-lg"><i class="lg-panic"></i>恐慌广度</span>'
    + '<span class="it-lg"><i class="lg-ldc"></i>跌停家数分位（反向）</span>'
    + (allAPct == null ? '' : '<span class="it-lg"><i class="lg-alla" style="background:var(--'
      + (allAPct >= 0 ? 'up' : 'down') + ')"></i>全A 880008 '
      + '<b style="color:var(' + (allAPct >= 0 ? '--up' : '--down') + ')">' + (allAPct >= 0 ? '+' : '') + num(allAPct, 2) + '%</b>'
      + '（面积=累计）</span>')
    + '<span class="it-lg"><i class="lg-ice"></i>冰点（&lt;' + ICE_THRESHOLD + '）</span>'
    + '<span>两线同向：低值=恐慌</span><span>参考线 10 / 90</span>'
    + '<span>近 ' + nPts + ' 个交易日</span></div>'
    + panicChart(p, allA) + '</div>';
}

export function panicHtml(p, allA) {
  if (!p) return '<p class="it-muted">恐慌广度加载中…（/api/panic）</p>';
  if (!p.ok) {
    return '<p class="it-muted">恐慌广度暂不可用：' + esc(p.error || p.hint || p.detail || 'no data') + '</p>';
  }
  const st = PANIC_CLS[p.state] || 'normal';
  // 量能项（2026-10-29 第四项）：必须标清楚是盘中预估还是收盘实际，以及为何没计入
  const VOL_MARK = { forecast: '预估', actual: '实际', up_day: '上涨日不计入',
    no_amount: '无数据', thin_sample: '样本不足' };
  const VOL_KIND = { forecast: '预估', actual: '实际' };
  const items = (p.items || []).map((x) => {
    const isVol = x.key === 'amount';
    const nd = isVol ? 3 : ((x.value != null && Math.abs(x.value) < 1) ? 3 : 2);
    const valCls = x.key === 'median' ? cls(x.value) : '';
    const pq = (x.percentile == null || isNaN(x.percentile))
      ? 0 : Math.max(0, Math.min(100, Number(x.percentile)));
    const mark = isVol
      ? (x.state === 'in' ? (VOL_KIND[x.kind] || '') : (VOL_MARK[x.state] || ''))
      : '';
    const lab = isVol ? ('量能（成交额/昨日）' + (mark ? ' · ' + mark : '')) : x.label;
    const valDisp = x.value == null ? '—' : (num(x.value, nd) + (x.unit || ''));
    const tip = isVol
      ? '量能 当前 ' + (x.value == null ? '—' : (num(x.value, 3) + '×')) + '（今日成交额 ÷ 昨日全天额）；同日刻比 '
        + (x.ratio_same_time == null ? '—' : (num(x.ratio_same_time, 3) + '×')) + '（与预估比背离=盘中节奏差异，不改分）'
        + (mark ? '；口径：' + mark : '')
        + '；2026-11-19 起量能**不参与打分**，只在冰点区做确认标签'
        + (x.confirm ? '（当前：' + x.confirm + '）' : '')
      : (x.label + ' 当前 ' + valDisp + '，处于过去 '
        + num(p.window, 0) + ' 个交易日分位 ' + num(x.percentile, 1));
    const volTag = isVol ? (x.confirm || '不参与打分') : ('分位 ' + num(x.percentile, 1));
    return '<div class="it-pitem" style="--pq:' + pq.toFixed(1) + '%" title="' + esc(tip) + '">'
      + '<span class="it-pitem-k">' + esc(lab)
      + (x.count != null ? '<span class="it-pitem-c">' + num(x.count, 0) + ' 家</span>' : '') + '</span>'
      + '<span class="it-pitem-v ' + valCls + '">' + esc(valDisp) + '</span>'
      + '<span class="it-pitem-q">' + esc(volTag) + '</span></div>';
  }).join('');
  const stg = (p.stage && p.stage.label) ? (esc(p.stage.label) + '（' + esc(p.stage.date || '') + '）') : '—';
  const modeTxt = p.mode === 'live' ? '（盘中）' : (p.mode === 'close' ? '（收盘）' : '（已收盘）');
  return '<div class="it-panic">'
    + '<div class="it-panic-hero">'
    + '<div class="it-panic-lab">恐慌广度</div>'
    + '<div class="it-panic-val ' + st + '">' + num(p.value, 1) + '</div>'
    + '<span class="it-pb-state ' + st + '">' + esc(p.state || '—') + '</span>'
    + '<div class="it-panic-lab">0–100 · 低值=恐慌</div>'
    + '</div>'
    + '<div class="it-pitems">' + items + '</div>'
    + panicBoxHtml(p, allA)
    + '</div>'
    + '<div class="it-pfoot">'
    + '<span>六阶段：<b>' + stg + '</b></span>'
    + '<span>数据时点：<b>' + esc(p.asof || '') + '</b>' + modeTxt + '</span>'
    + '<span>历史分位 <b>' + num(p.window, 0) + '</b> 日</span>'
    + '<span>来源：<b>' + esc(p.source || '') + '</b></span>'
    + '</div>';
}
