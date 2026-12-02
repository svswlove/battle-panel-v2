/* ============================================================================
 * engine/web/kline_f10.js — 弹窗 K 线外挂 F10 基础信息卡
 * ----------------------------------------------------------------------------
 * v1（2026-10-20 · 01）：估值/资金/股东与风险三组，所有周期档显示。
 * v1.5（派活方热修）：仅日线档显示 + 非个股（ETF/板块码）收起。
 * v2（2026-10-20 · 02）：字体加大；业绩年度 CSS 柱；融资融券 mini 折线（canvas）。
 * v3（2026-10-20 · 03，任务书 20261020_03）：
 *   - 业绩改为**最近 12 季单季净利**柱状图（同季同比% 上色，X 轴 Q1–Q4 按年分组）；
 *     数据源 = 通达信 F10 主要财务指标（cwfx+zyzb），服务端已是单季口径，**不做差分**；
 *   - **股东户数独立一栏**：季度序列柱状图（柱=户数，下方标报告期，最新期标环比% 红增绿减）；
 *     数据源 = gdyj+gdrs 30 期序列（本轮攻坚成果）；无序列退回单期文字；
 *   - 其余（估值/资金/融资融券/北向/增减持/预测）不动。
 * 取数：GET /api/f10_brief/<ts_code>（v1/v2 契约只增不改：v3 新增 perf_q / gdhs）。
 * 边界：只链式包 KLineApp.open/setPeriod/close（标志 __f10Hooked），不改内部；
 *       缺值「—」、防闪 sig、20s 去抖、title 口径标注全部沿用。
 * ==========================================================================*/
(function () {
  "use strict";

  var PANEL_ID = "kF10Panel";
  var FETCH_TTL = 20000;          // 同一票 20s 内不重复请求（本地去抖）
  var st = { code: null, name: "", open: false, at: 0, seq: 0, busy: false, sig: "", nonStock: false };

  function panel() { return document.getElementById(PANEL_ID); }
  function modal() { return document.getElementById("klineModal"); }
  // 当前周期以药丸按钮的 .on 为准（kline_lc.js syncPeriodUI 维护）：只在日线档亮侧边栏
  function curPeriod() {
    var b = document.querySelector("#klineModal button[data-period].on");
    return b ? (b.dataset.period || "") : "d";
  }
  function isDaily() { return curPeriod() === "d"; }
  // 个股才有 F10：板块/指数码（.TI/.THS 等）直接不弹；ETF/基金由数据层再判（见 render）
  function isStockCode(c) { return /^\d{6}\.(?:SH|SZ|BJ)$/.test(String(c || "")); }
  function isNum(v) { return v !== null && v !== undefined && v !== "" && isFinite(Number(v)); }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  // 市值亿元：≥100 亿 1 位小数，否则 2 位
  function fmtYi(v) {
    if (!isNum(v) || Number(v) <= 0) return "—";
    var n = Number(v) / 1e8;
    return (n >= 100 ? n.toFixed(1) : n.toFixed(2)) + "亿";
  }
  // 净额带正负号（亿元 2 位）
  function fmtNet(v) {
    if (!isNum(v)) return "—";
    var n = Number(v) / 1e8;
    return (n > 0 ? "+" : "") + n.toFixed(2) + "亿";
  }
  function fmtRatio(v) {
    if (!isNum(v)) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + n.toFixed(2) + "%";
  }
  function fmtInt(v) {
    if (!isNum(v)) return "—";
    return String(Math.round(Number(v)));
  }
  function fmtPct(v) {
    return isNum(v) ? Number(v).toFixed(1) + "%" : "—";
  }
  function netCls(v) {
    if (!isNum(v)) return "";
    return Number(v) > 0 ? "kfp-up" : (Number(v) < 0 ? "kfp-down" : "");
  }
  function fmtDate(v) { return v ? String(v) : "—"; }

  // 刷新时间口语化（2026-10-30 主人标注 44：「不需要标这么详细，大概时间就行」）：
  //   <1 分钟「刚刚」/ <60 分钟「N分钟前」/ <24 小时「N小时前」/ 其余「N天前」。
  //   精确时间不丢，放 title 里；解析失败（空/非标准格式）原样返回，不猜。
  function relAsof(v) {
    var s = String(v == null ? "" : v).trim();
    if (!s) return "";
    var m = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$/.exec(s);
    if (!m) return s;
    var t = new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0)).getTime();
    if (!isFinite(t)) return s;
    var diff = Date.now() - t;
    if (diff < 0) diff = 0;
    var min = Math.floor(diff / 60000);
    if (min < 1) return "刚刚";
    if (min < 60) return min + "分钟前";
    var hr = Math.floor(min / 60);
    if (hr < 24) return hr + "小时前";
    return Math.floor(hr / 24) + "天前";
  }

  function cell(k, v, cls, title) {
    return '<div title="' + esc(title || k) + '"><span class="k">' + esc(k) + "</span>" +
      '<span class="v ' + (cls || "") + '">' + v + "</span></div>";
  }
  // PE/PB 行（v11 · 2026-10-20）：值 + 横向分位柱条 + 右对齐百分位，**各占一整行**。
  //   配色原则（关键）：估值分位不是涨跌，禁用红绿语义（红=便宜/绿=贵 会与 A 股红涨绿跌打架）。
  //   → 用**中性色 + 深浅**表达：分位越高（越贵）柱越深、越低越浅，统一取 --dim 的不同透明度；
  //     文字 % 才是主信息，色只做辅助。缺值 → 空槽 + 「—」。
  function cellBar(k, v, pct, title) {
    var has = isNum(pct);
    var p = has ? Math.max(0, Math.min(100, Number(pct))) : 0;
    // 柱条：底槽 + 填充；填充宽度 = 分位比例，颜色深浅随分位（10%~55% 透明度）
    var fillAlpha = has ? (0.10 + p / 100 * 0.45) : 0;
    var bar = '<span class="kfp-pbar" title="' +
      esc(has ? ("历史分位 " + fmtPct(pct) + "（越高越贵；中性色深浅，非涨跌语义）") : "历史分位 —") +
      '"><i style="width:' + p.toFixed(1) + '%;opacity:' + fillAlpha.toFixed(2) + '"></i></span>';
    var pctTxt = has ? formatPct(pct) : "—";
    return '<div class="kfp-row" title="' + esc(title || k) + '">' +
      '<span class="k">' + esc(k) + "</span>" +
      '<span class="v">' + v + "</span>" +
      bar +
      '<span class="kfp-pct">' + pctTxt + "</span></div>";
  }
  // 分位百分比：1 位小数（与 v10 前一致）
  function formatPct(v) { return isNum(v) ? Number(v).toFixed(1) + "%" : "—"; }

  function headHtml(d) {
    var m = document.getElementById("klineTitle");
    var t = (m && m.textContent) || "";
    var name = st.name || (t.replace(/\s*\d{6}\.(SH|SZ|BJ)\s*$/, "").trim());
    return '<div class="kfp-head"><span class="kfp-title">' + esc(name || "F10") + "</span>" +
      '<span class="kfp-time" title="' + esc((d && d.asof) || "") + '">' + esc(relAsof(d && d.asof)) + "</span></div>";
  }

  function planRow(p) {
    if (!p) return "";
    var cut = (p.dir || "").indexOf("减持") >= 0;   // 减持红色标记
    var txt = (p.dir || "—") + " · " + (p.status || "—") + " · " + (p.who || "—") +
      (p.role ? "（" + p.role + "）" : "");
    return '<div class="kfp-plan' + (cut ? " kfp-cut" : "") + '" ' +
      'title="' + esc("股东增减持计划（公告日 " + fmtDate(p.date) + "）· 来源：通达信 F10") + '">' +
      '<span class="kfp-plan-date">' + esc(fmtDate(p.date)) + "</span> " + esc(txt) + "</div>";
  }

  function northRow(n) {
    if (!n) return '<div class="kfp-empty">北向持股 —</div>';
    var chg = isNum(n.chg_pct)
      ? ' <i class="kfp-sub ' + (Number(n.chg_pct) >= 0 ? "kfp-up" : "kfp-down") + '">较上期 ' +
        fmtRatio(n.chg_pct) + "</i>" : "";
    return '<div class="kfp-line" title="' + esc("北向持股为季度口径（沪深股通，季报日）· 来源：通达信 F10") +
      '">' + fmtDate(n.date) + " 持股 " + fmtRatio(n.ratio) + chg + "</div>";
  }

  function forecastRow(f) {
    if (!f) return '<div class="kfp-empty">预测EPS —</div>';
    return '<div class="kfp-line" title="' + esc("机构盈利预测 EPS（未来三年预测最近年）· 来源：通达信 F10") + '">' +
      (f.year ? esc(f.year) + "年 " : "") +
      (isNum(f.eps) ? Number(f.eps).toFixed(2) : "—") +
      (isNum(f.org_count) ? ' <i class="kfp-sub">' + fmtInt(f.org_count) + "家机构</i>" : "") +
      "</div>";
  }

  // ---- 主题色读取（canvas 不能用 CSS 变量，需运行时取） ----
  function cssVar(name, fallback) {
    try {
      var v = getComputedStyle(document.documentElement).getPropertyValue(name);
      return (v && v.trim()) || fallback;
    } catch (e) { return fallback; }
  }
  // 坐标轴数值格式：亿元，绝对值 ≥100 取整、否则 1 位小数
  function fmtAxis(v) {
    if (!isFinite(v)) return "";
    var a = Math.abs(v);
    return a >= 100 ? String(Math.round(v)) : v.toFixed(1);
  }
  // 报告期月份 → 季度（3→1、6→2、9→3、12→4；非标准报告期返回 0）
  function qOfMonth(rq) {
    var m = parseInt(String(rq || "").slice(5, 7), 10);
    if (m === 3) return 1;
    if (m === 6) return 2;
    if (m === 9) return 3;
    if (m === 12) return 4;
    return 0;
  }
  // 短年代码（'2024-03-31' → '24'），只在年度分组首柱显示，不写年份全称
  function shortYear(rq) { return String(rq || "").slice(2, 4); }

  // 坐标轴/网格配色（v5 · 2026-10-20）：必须随主题走，不能写死浅灰——
  //   暗主题浅灰可读，但切到亮主题后同一浅灰会「发白看不清」（主人原话）。
  //   dimCol=刻度/时间轴文字（取 --dim），gridCol=网格/刻度线（取 --line 半透）。
  function axisColors() {
    return {
      dim: cssVar("--dim", "rgba(160,170,185,.95)"),
      grid: cssVar("--line", "rgba(150,160,180,.20)"),
    };
  }
  // 把任意 CSS 颜色值加上透明度（hex/rgb/rgba 都吃）；解析失败则原样返回
  function withAlpha(color, alpha) {
    var s = String(color || "").trim();
    var hex = /^#([0-9a-f]{6})$/i.exec(s);
    if (hex) {
      var nn = parseInt(hex[1], 16);
      return "rgba(" + ((nn >> 16) & 255) + "," + ((nn >> 8) & 255) + "," + (nn & 255) +
             "," + alpha + ")";
    }
    var hex3 = /^#([0-9a-f]{3})$/i.exec(s);
    if (hex3) {
      var h = hex3[1];
      var r3 = parseInt(h[0] + h[0], 16), g3 = parseInt(h[1] + h[1], 16), b3 = parseInt(h[2] + h[2], 16);
      return "rgba(" + r3 + "," + g3 + "," + b3 + "," + alpha + ")";
    }
    var rgb = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)/i.exec(s);
    if (rgb) return "rgba(" + rgb[1] + "," + rgb[2] + "," + rgb[3] + "," + alpha + ")";
    return s;
  }
  // canvas 悬停：按 x 定位柱索引 → 设原生 title（主人要求「数值只留 title 悬停」）
  //   v7：可选的 cv.__tipOf(x, y) 优先（用于「悬停年度虚影 → 显示年度合计」），
  //   返回非空字符串即用它；否则回落到按索引取季度 title。
  function bindBarHover(cv, n, tipOf) {
    if (!cv || cv.__hoverBound) return;
    cv.__hoverBound = true;
    cv.addEventListener("mousemove", function (ev) {
      var box = cv.getBoundingClientRect();
      var x = ev.clientX - box.left, y = ev.clientY - box.top;
      var t = null;
      try { if (typeof cv.__tipOf === "function") t = cv.__tipOf(x, y); } catch (e) { t = null; }
      if (t == null) {
        var idx = cv.__geom ? cv.__geom(x) : -1;
        t = (idx >= 0 && idx < n && tipOf) ? (tipOf(idx) || "") : null;
      }
      cv.title = t || "";
    }, { passive: true });
    cv.addEventListener("mouseleave", function () { cv.title = ""; }, { passive: true });
  }

  // 圆角矩形填充（老浏览器无 roundRect → 退化为直角，不影响信息）
  function fillRoundRect(g, x, y, w, h, r) {
    if (w <= 0 || h <= 0) return;
    if (typeof g.roundRect === "function") {
      g.beginPath(); g.roundRect(x, y, w, h, r); g.fill(); return;
    }
    g.fillRect(x, y, w, h);
  }

  // ---- 业绩柱状图（v7 · 2026-10-20）：年度虚影包裹 + 单季柱 ----
  // 主人 v7 要求：同一年的四个季度用一根半透明「虚影柱」整体包裹（虚影高 = 该年四季度净利合计），
  //   虚影顶端标年度合计（正红负绿），季度柱仍画在虚影底部，便于年度间横向比较。
  // 沿用 v4 既定：柱顶无数字（数值走 title）、左侧 Y 轴标尺（亿元）、柱窄、跨年竖直虚线、
  //   时间轴短年 + Q1–Q4。数据来源不变（perf_q.periods，服务端单季口径，前端不做差分）。
  // 【重要】只有 **4 季齐全** 的年度才画虚影 + 标合计；不足 4 季（当年只到 Q2、最早年被 12 期截断）
  //   不画虚影不标合计 —— 否则把半年数据当「年度合计」是编造。其季度柱照常显示。
  function perfBlock(pq) {
    if (!pq || !pq.periods || !pq.periods.length) return "";   // 无数据 → 整块不显示
    var n = pq.periods.length;
    var last = pq.periods[0];
    var yoyLine = (isNum(last.yoy_net) || isNum(last.rev_yoy))
      ? '净利 <b class="' + netCls(last.yoy_net) + '">' + fmtRatio(last.yoy_net) + "</b>" +
        ' · 营收 <b class="' + netCls(last.rev_yoy) + '">' + fmtRatio(last.rev_yoy) + "</b>" +
        ' <i class="kfp-sub">同季同比</i>' : "";
    // v11：去掉占整行的分节标题；单位/口径压成右上角 9px 小标签（不占行高）
    return '<div class="kfp-cap">单季净利 · 亿</div>' +
      '<canvas class="kfp-perf-cv" title="浅色虚影柱=该年度**四季度净利合计**（仅 4 季齐全的年份绘制，' +
      '顶部标合计亿元）；实柱=单季净利，柱色按同季同比红涨绿跌；竖直虚线=年度分隔。' +
      '来源：通达信 F10 主要财务指标（cwfx+zyzb，服务端已是单季口径）"></canvas>' +
      (yoyLine ? '<div class="kfp-perf-yoy">' + esc(last.rq.slice(0, 7)) + " " + yoyLine + "</div>"
               : "");
  }

  // 按 year 分组（组内按 q 正序），算出每组的「合计 / 季数」。
  //   v7 口径（2026-10-20 主人验收后回退）：虚影高 = **年度合计**，且只有 4 季齐全的年度才画虚影/标合计。
  //   （v8 曾改「季均 + 所有年度都画」，主人反馈顶部文字互相遮挡、更丑 → 回退 v7。）
  //   v10（2026-10-20 · 任务书 20261020_10）：可用性判定改读后端 `years` 聚合（最近 24 季按年），
  //   这样最早那年即使图面只有 1–2 根柱（被 12 期展示窗口截断），只要真实凑齐 4 季也能画年度合计虚影。
  //   返回 [{year, items[], sum, count, qs, complete, partial, visCount}]，按年份升序（时间从左到右）。
  //     · sum/count 优先取 `years[year]`（24 季口径，含窗口外季度）；无 years 时回落按 items 自算
  //     · complete = years[year].count === 4 且 sum 有效
  //     · visCount = 该年在展示窗口内可见的季数（虚影宽度只按它）
  //     · partial = complete 且 visCount < 4（部分季度在显示窗口外）
  function perfGroups(periods, years) {
    years = years || {};
    var byYear = {}, order = [];
    for (var i = 0; i < periods.length; i++) {
      var p = periods[i];
      var y = p.year;
      if (!byYear[y]) { byYear[y] = []; order.push(y); }
      byYear[y].push(p);
    }
    order.sort(function (a, b) { return a - b; });
    var out = [];
    for (var k = 0; k < order.length; k++) {
      var y2 = order[k], items = byYear[y2];
      items.sort(function (a, b) { return (a.q || 0) - (b.q || 0); });
      // ① 展示窗口内自算（回落用）
      var vSum = 0, vCount = 0, qs = [];
      for (var j = 0; j < items.length; j++) {
        if (!isNum(items[j].net)) continue;         // 缺值季不参与合计（不补 0）
        vSum += Number(items[j].net);
        vCount++;
        if (items[j].q) qs.push(items[j].q);
      }
      qs.sort(function (a, b) { return a - b; });
      // ② 优先用后端 24 季聚合（含展示窗口外的季度）
      var yk = String(y2), agg = years[yk];
      var aggCount = (agg && isNum(agg.count)) ? Number(agg.count) : null;
      var aggSum = (agg && isNum(agg.sum)) ? Number(agg.sum) : null;
      var count = (aggCount !== null) ? aggCount : vCount;
      var sum = (aggSum !== null) ? aggSum : (vCount ? vSum : null);
      var complete = count === 4 && sum !== null;
      out.push({
        year: y2, items: items,
        sum: sum,
        count: count,
        visCount: vCount,                            // 展示窗口内可见季数（虚影宽度用）
        qs: qs,
        complete: complete,
        partial: complete && vCount < 4,             // 有季度在显示窗口外
      });
    }
    return out;
  }

  function drawPerf(cv, periods, years) {
    if (!cv || !periods || !periods.length) return;
    var dpr = window.devicePixelRatio || 1;
    // v7：104 → 120px（顶部年度合计文字 + 虚影需要空间）
    var W = cv.clientWidth || 290, H = cv.clientHeight || 120;
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(H * dpr);
    var g = cv.getContext("2d");
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);

    // ① 按年度分组 → 展平成「时间升序」的绘制序列（组内 Q1..Q4）
    var groups = perfGroups(periods, years);
    var flat = [], gi = [], i, j;
    for (i = 0; i < groups.length; i++) {
      for (j = 0; j < groups[i].items.length; j++) { flat.push(groups[i].items[j]); gi.push(i); }
    }
    var n = flat.length;
    if (!n) return;

    var axisW = 30, padR = 3, padT = 14, axisH = 14;   // padT 加大：顶部合计文字位
    var plotL = axisW, plotR = W - padR, plotT = padT, plotB = H - axisH;
    if (plotR - plotL < 10 || plotB - plotT < 10) return;

    // 悬停几何：x → 展平后的柱索引（供 bindBarHover 的季度 title 用）
    cv.__geom = function (x) {
      var slot0 = (plotR - plotL) / n;
      if (x < plotL || x > plotR) return -1;
      return Math.min(n - 1, Math.floor((x - plotL) / slot0));
    };

    // ② 量程：按「年度合计」定（v7 口径，已回退；含负值 → 取正负两侧绝对值的较大者），上方留 8% 余量。
    //   不完整年度不参与虚影，但其季度值仍要能显示 → 与单季极值一起取包络，保证都不越界。
    var maxV = 0, minV = 0;
    for (i = 0; i < groups.length; i++) {
      if (!groups[i].complete) continue;      // 只有完整年度的合计参与量程
      if (groups[i].sum > maxV) maxV = groups[i].sum;
      if (groups[i].sum < minV) minV = groups[i].sum;
    }
    for (i = 0; i < n; i++) {
      var qv = isNum(flat[i].net) ? Number(flat[i].net) : null;
      if (qv === null) continue;
      if (qv > maxV) maxV = qv;
      if (qv < minV) minV = qv;
    }
    if (!(maxV > minV)) { maxV = 1; minV = 0; }
    var spanV = maxV - minV;
    maxV += spanV * 0.08;
    var yAt = function (vv) { return plotB - (plotB - plotT) * ((vv - minV) / (maxV - minV)); };

    var ac = axisColors();
    var dimCol = ac.dim;
    var gridCol = withAlpha(ac.grid, 0.20);
    g.font = '9px "Microsoft YaHei UI", system-ui, sans-serif';

    // ③ 左侧 Y 轴标尺（基于年度合计量程重算；单位「亿」保留）
    var ticks = 3;
    g.textAlign = "right";
    g.textBaseline = "middle";
    for (var t = 0; t <= ticks; t++) {
      var tv = minV + (maxV - minV) * (t / ticks);
      var ty = yAt(tv);
      g.strokeStyle = gridCol;
      g.lineWidth = 1;
      g.beginPath();
      g.moveTo(plotL, Math.round(ty) + 0.5);
      g.lineTo(plotR, Math.round(ty) + 0.5);
      g.stroke();
      g.fillStyle = dimCol;
      g.fillText(fmtAxis(tv), plotL - 4, ty);
    }
    g.textAlign = "left";
    g.textBaseline = "top";
    g.fillStyle = dimCol;
    g.fillText("亿", 1, 0);

    var slot = (plotR - plotL) / n;          // 每「季度」一格
    var barW = Math.max(3, slot * 0.55);     // 季度柱宽（v4 既定：格宽 55%）
    var baseY = yAt(0);
    var upCol = cssVar("--up", "#ff5b5b");
    var downCol = cssVar("--down", "#35c97f");

    // ④ 年度虚影柱（先画，季度柱压在上面）：覆盖该年整段宽度，高 = **年度合计**（v7 口径，已回退）
    //   只有 4 季齐全的年度才画虚影 + 标合计；不足 4 季（当年只到 Q2、最早年被 12 期截断）
    //   不画不标 —— 否则把半年数据当「年度合计」是编造。其季度柱照常显示。
    var ghostRects = [];                     // 供悬停判定 {x0,x1,yTop,sum,count,qs,year}
    var ghostIdx = 0;                        // 相邻虚影序号：用于顶部文字交替高度错行（防横向重叠）
    g.textAlign = "center";
    g.textBaseline = "bottom";
    for (i = 0; i < groups.length; i++) {
      var grp = groups[i];
      if (!grp.complete) continue;           // 不足 4 季 → 不画虚影、不标合计
      // 该年覆盖的 x 区间：从首季中心 - slot/2 到末季中心 + slot/2
      var firstIdx = -1, lastIdx = -1;
      for (j = 0; j < n; j++) if (gi[j] === i) { if (firstIdx < 0) firstIdx = j; lastIdx = j; }
      if (firstIdx < 0) continue;
      var x0 = plotL + slot * firstIdx + slot * 0.06;
      var x1 = plotL + slot * (lastIdx + 1) - slot * 0.06;
      var gw = x1 - x0;
      if (gw <= 1) continue;
      var ySum = yAt(grp.sum);
      var gTop = Math.min(ySum, baseY), gH = Math.abs(baseY - ySum);
      if (gH < 1) gH = 1;
      var isPos = grp.sum >= 0;
      g.fillStyle = withAlpha(isPos ? upCol : downCol, 0.12);   // 半透明虚影
      fillRoundRect(g, x0, gTop, gw, gH, 2);
      // v10：宽度只按「可见季度」覆盖（首年可能只覆盖 1–2 个 slot），高度仍是完整年度合计；
      //   partial=true 表示该年有季度在展示窗口外（多取的 24 季里有，但图上不画柱）。
      ghostRects.push({ x0: x0, x1: x1, yTop: gTop, sum: grp.sum,
                        count: grp.count, visCount: grp.visCount, qs: grp.qs,
                        year: grp.year, partial: !!grp.partial });

      // ⑤ 顶部标注（回退 v7）：只写合计数值 `862.28亿`，正红负绿，字号 9px（与轴标签同号，防遮挡）。
      //   相邻年度交替抬高/压低 10px 错行 —— 两根虚影顶接近时文字不会横向叠在一起。
      var cxg = (x0 + x1) / 2;
      var stagger = (ghostIdx % 2 === 0) ? 0 : 10;    // 偶数根在上、奇数根下移
      ghostIdx++;
      var baseTy = Math.max(10, gTop - 2 - stagger);
      g.font = '9px "Microsoft YaHei UI", system-ui, sans-serif';
      g.textAlign = "center";
      g.fillStyle = isPos ? upCol : downCol;
      g.fillText(grp.sum.toFixed(2) + "亿", cxg, baseTy);
    }

    // ⑥ 季度柱（压在虚影上）
    for (i = 0; i < n; i++) {
      var cx2 = plotL + slot * (i + 0.5);
      if (!isNum(flat[i].net)) continue;
      var y2 = yAt(Number(flat[i].net));
      var top = Math.min(y2, baseY), hgt = Math.abs(baseY - y2);
      if (hgt < 1) hgt = 1;
      var yoy = flat[i].yoy_net;
      g.fillStyle = isNum(yoy) ? (Number(yoy) >= 0 ? upCol : downCol) : dimCol;
      g.globalAlpha = 0.85;
      g.fillRect(cx2 - barW / 2, top, barW, hgt);
      g.globalAlpha = 1;
    }

    // ⑦ 年度分隔：竖直虚线（保留；虚影本身也能看出年度边界，两者叠加更清晰）
    g.save();
    g.setLineDash([3, 3]);
    g.strokeStyle = withAlpha(ac.grid, 0.55);
    g.lineWidth = 1;
    for (i = 1; i < n; i++) {
      if (flat[i].year === flat[i - 1].year) continue;
      var bx = plotL + slot * i;
      g.beginPath();
      g.moveTo(Math.round(bx) + 0.5, plotT);
      g.lineTo(Math.round(bx) + 0.5, plotB);
      g.stroke();
    }
    g.restore();

    // ⑧ 底部时间轴：年度首柱标短年，其余 Q1–Q4
    g.strokeStyle = withAlpha(ac.grid, 0.35);
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(plotL, Math.round(plotB) + 0.5);
    g.lineTo(plotR, Math.round(plotB) + 0.5);
    g.stroke();
    g.textAlign = "center";
    g.textBaseline = "top";
    var lblEvery = slot >= 16 ? 1 : 2;
    for (i = 0; i < n; i++) {
      var cx3 = plotL + slot * (i + 0.5);
      var newYear = i === 0 || flat[i].year !== flat[i - 1].year;
      g.strokeStyle = newYear ? withAlpha(ac.grid, 0.55) : withAlpha(ac.grid, 0.30);
      g.beginPath();
      g.moveTo(Math.round(cx3) + 0.5, plotB);
      g.lineTo(Math.round(cx3) + 0.5, plotB + (newYear ? 4 : 2));
      g.stroke();
      if (!newYear && lblEvery > 1 && (i % lblEvery) !== 0) continue;
      g.fillStyle = dimCol;
      g.fillText(newYear ? shortYear(flat[i].rq) : ("Q" + flat[i].q), cx3, plotB + 4);
    }

    // ⑨ 悬停：优先命中虚影（返回年度合计说明），否则回落季度 title（由 bindBarHover 处理）。
    //   v10：若该年有季度在展示窗口外（partial），title 里明确注明，避免误以为图上柱数=季度数。
    cv.__tipOf = function (x, y) {
      for (var k2 = 0; k2 < ghostRects.length; k2++) {
        var r = ghostRects[k2];
        if (x >= r.x0 && x <= r.x1 && y >= r.yTop - 14 && y <= plotB) {
          var note = r.partial
            ? "（合计取自最近 24 季聚合，" + (r.count - r.visCount) + " 个季度在显示窗口外未画柱）"
            : "（虚影=年度合计，实柱=单季）";
          return r.year + "年 · 四季度净利合计 " + r.sum.toFixed(2) + "亿 · " +
            r.count + "季" + note;
        }
      }
      return null;
    };
    cv.__ghostCount = ghostRects.length;    // 探针：本图实际画了几根虚影
    cv.__ghostInfo = ghostRects.map(function (r) {   // 探针：虚影明细（验收用）
      return { year: r.year, sum: r.sum, count: r.count, visCount: r.visCount,
               qs: r.qs, partial: r.partial };
    });
  }

  // ---- 股东户数（v4 · 2026-10-20）：柱=户数 + 折线=期末价（归一化同区），连续时间轴 ----
  // 数据来源：/api/f10_brief 的 gdhs.periods（通达信 F10 gdyj+gdrs 30 期取 12）；
  // 无序列 → 整块不显示（调用方保证资金组仍显示 v1 单期文字）。
  function gdhsBlock(g, holders, holderReport) {
    if (!g || !g.periods || g.periods.length < 2) return "";   // <2 期画不出趋势 → 整块不显示
    var last = g.periods[0];
    var head = (isNum(last.holders) ? Number(last.holders).toLocaleString() : "—") +
      ' <b class="' + netCls(last.chg_pct) + '">' + fmtRatio(last.chg_pct) + "</b>" +
      (isNum(last.avg_hold) ? ' <i class="kfp-sub">户均 ' + Number(last.avg_hold).toFixed(0) +
        "股</i>" : "");
    // v11：去掉占整行的分节标题；「柱=户数 线=股价」+ 期数压成同一行右侧小字（不占行高）
    return '<div class="kfp-gd-head" title="最新一期股东户数与环比；报告期 ' + esc(last.rq) +
      '。来源：通达信 F10 股东户数（gdyj+gdrs，季度序列）">' +
      '<span class="kfp-gd-num">' + head + "</span>" +
      ' <i class="kfp-sub kfp-gd-legend">柱=户数 线=股价 · ' + g.periods.length + "期</i></div>" +
      '<canvas class="kfp-gd-cv" title="柱=各期股东户数（归一）；橙线=同期期末股价（归一，' +
      '独立量程）；柱色按环比红增绿减。来源：通达信 F10 股东户数（gdyj+gdrs）"></canvas>';
  }

  function drawGdhs(cv, periods) {
    if (!cv || !periods || periods.length < 2) return;
    var dpr = window.devicePixelRatio || 1;
    var W = cv.clientWidth || 290, H = cv.clientHeight || 96;
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(H * dpr);
    var g = cv.getContext("2d");
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);

    var n = periods.length;
    var padL = 3, padR = 3, padT = 12, axisH = 14;   // padT 留图例文字位
    var plotL = padL, plotR = W - padR, plotT = padT, plotB = H - axisH;
    if (plotR - plotL < 10 || plotB - plotT < 10) return;
    cv.__geom = function (x) {
      var slot = (plotR - plotL) / n;
      if (x < plotL || x > plotR) return -1;
      return Math.min(n - 1, Math.floor((x - plotL) / slot));
    };

    var hs = [], ps = [], i;
    for (i = 0; i < n; i++) {
      hs.push(isNum(periods[i].holders) ? Number(periods[i].holders) : null);
      ps.push(isNum(periods[i].close) ? Number(periods[i].close) : null);
    }
    var hNums = hs.filter(function (x) { return x !== null; });
    if (!hNums.length) return;
    var hMax = Math.max.apply(null, hNums), hMin = Math.min.apply(null, hNums);
    // 柱高归一：min..max 压缩区间（户数变化幅度通常 <3 倍），留 15% 底部余量
    var span = hMax - hMin;
    if (!(span > 0)) span = hMax || 1;
    var base = Math.max(0, hMin - span * 0.15);
    var hAt = function (vv) {
      return plotB - (plotB - plotT) * ((vv - base) / ((hMax - base) || 1));
    };
    // 折线独立量程（同区归一），保证与柱可分辨
    var pNums = ps.filter(function (x) { return x !== null; });
    var pMin = pNums.length ? Math.min.apply(null, pNums) : 0;
    var pMax = pNums.length ? Math.max.apply(null, pNums) : 1;
    if (!(pMax > pMin)) { pMax = pMin + 1; }
    var pAt = function (vv) {
      return plotB - (plotB - plotT) * ((vv - pMin) / (pMax - pMin));
    };

    var slot = (plotR - plotL) / n;
    var barW = Math.max(3, slot * 0.55);
    var baseLine = plotB;
    var upCol = cssVar("--up", "#ff5b5b");
    var downCol = cssVar("--down", "#35c97f");
    var lineCol = cssVar("--warn", "#ffb020");
    var ac2 = axisColors();

    // 柱 = 户数
    for (i = 0; i < n; i++) {
      if (hs[i] === null) continue;
      var cx = plotL + slot * (i + 0.5);
      var ty = hAt(hs[i]);
      var hgt = Math.max(1, baseLine - ty);
      var chg = periods[i].chg_pct;
      g.fillStyle = isNum(chg) ? (Number(chg) >= 0 ? upCol : downCol) : withAlpha(ac2.grid, 0.85);
      g.globalAlpha = 0.55;                     // 柱半透明，折线压在上面更清晰
      g.fillRect(cx - barW / 2, ty, barW, hgt);
      g.globalAlpha = 1;
    }

    // 折线 = 期末股价（明显对比色、2px、节点小圆点）
    g.strokeStyle = lineCol;
    g.lineWidth = 2;
    g.lineJoin = "round";
    g.beginPath();
    var started = false;
    for (i = 0; i < n; i++) {
      if (ps[i] === null) { started = false; continue; }
      var px = plotL + slot * (i + 0.5), py = pAt(ps[i]);
      if (!started) { g.moveTo(px, py); started = true; }
      else g.lineTo(px, py);
    }
    g.stroke();
    for (i = 0; i < n; i++) {
      if (ps[i] === null) continue;
      g.fillStyle = lineCol;
      g.beginPath();
      g.arc(plotL + slot * (i + 0.5), pAt(ps[i]), 1.9, 0, Math.PI * 2);
      g.fill();
    }

    // 图例（顶部小字，颜色对应）
    g.font = '9px "Microsoft YaHei UI", system-ui, sans-serif';
    g.textAlign = "left";
    g.textBaseline = "top";
    var dimCol = ac2.dim;
    g.fillStyle = dimCol;
    g.fillText("户数", plotL, 0);
    g.fillStyle = lineCol;
    g.fillRect(plotL + 22, 3, 8, 2);
    g.fillText("股价", plotL + 33, 0);

    // 时间轴：连续等距刻度；年度首柱标短年（24/25/26），其余标 Q1–Q4（非标准报告期标 MM月）
    g.strokeStyle = withAlpha(ac2.grid, 0.35);
    g.lineWidth = 1;
    g.beginPath();
    g.moveTo(plotL, Math.round(plotB) + 0.5);
    g.lineTo(plotR, Math.round(plotB) + 0.5);
    g.stroke();
    g.textAlign = "center";
    g.textBaseline = "top";
    var lblEvery2 = slot >= 16 ? 1 : 2;
    for (i = 0; i < n; i++) {
      var cx2 = plotL + slot * (i + 0.5);
      var newYear = i === 0 || String(periods[i].rq).slice(0, 4) !==
                    String(periods[i - 1].rq).slice(0, 4);
      g.strokeStyle = newYear ? withAlpha(ac2.grid, 0.55) : withAlpha(ac2.grid, 0.30);
      g.beginPath();
      g.moveTo(Math.round(cx2) + 0.5, plotB);
      g.lineTo(Math.round(cx2) + 0.5, plotB + (newYear ? 4 : 2));
      g.stroke();
      if (!newYear && lblEvery2 > 1 && (i % lblEvery2) !== 0) continue;
      var q = qOfMonth(periods[i].rq);
      var lbl = newYear ? shortYear(periods[i].rq) : (q ? ("Q" + q)
                : (parseInt(String(periods[i].rq).slice(5, 7), 10) + "月"));
      g.fillStyle = dimCol;
      g.fillText(lbl, cx2, plotB + 4);
    }
  }

  // ---- 融资融券（v2 · 2026-10-20）：8 期融资余额 mini 折线（原生 canvas）+ 最新净买入 ----
  function drawRzrq(cv, rows) {
    var dpr = window.devicePixelRatio || 1;
    var W = cv.clientWidth || 290, H = cv.clientHeight || 60;
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(H * dpr);
    var g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    var vals = [];
    for (var i = 0; i < rows.length; i++)
      vals.push(isNum(rows[i].rz_balance) ? Number(rows[i].rz_balance) : null);
    var nums = vals.filter(function (v) { return v !== null; });
    if (nums.length < 2) return;
    var lo = Math.min.apply(null, nums), hi = Math.max.apply(null, nums);
    if (!(hi > lo)) { lo -= 1; hi += 1; }
    var pad = 4;
    var xAt = function (i) { return pad + (W - pad * 2) * (i / (vals.length - 1)); };
    var yAt = function (v) { return H - pad - (H - pad * 2) * ((v - lo) / (hi - lo)); };
    g.strokeStyle = withAlpha(axisColors().grid, 0.25);
    g.beginPath();
    g.moveTo(pad, H - pad);
    g.lineTo(W - pad, H - pad);
    g.stroke();
    // 折线方向染色：最新 vs 前一日，升红降绿（v5：色值取当前主题 --up/--down）
    var up = nums[nums.length - 1] >= nums[nums.length - 2];
    g.strokeStyle = withAlpha(up ? cssVar("--up", "#ff5b5b") : cssVar("--down", "#35c97f"), 0.85);
    g.lineWidth = 1.5;
    g.beginPath();
    var started = false;
    for (var k = 0; k < vals.length; k++) {
      if (vals[k] === null) { started = false; continue; }
      if (!started) { g.moveTo(xAt(k), yAt(vals[k])); started = true; }
      else g.lineTo(xAt(k), yAt(vals[k]));
    }
    g.stroke();
    var lastIdx = -1;
    for (var m = vals.length - 1; m >= 0; m--) if (vals[m] !== null) { lastIdx = m; break; }
    if (lastIdx >= 0) {
      g.fillStyle = withAlpha(up ? cssVar("--up", "#ff5b5b") : cssVar("--down", "#35c97f"), 1);
      g.beginPath();
      g.arc(xAt(lastIdx), yAt(vals[lastIdx]), 2.5, 0, Math.PI * 2);
      g.fill();
    }
  }

  function rzrqBlock(r) {
    if (!r || !r.length) return "";   // 非两融标的/无数据 → 整块不显示
    var r0 = r[0];                     // 后端给新→旧
    var bal = isNum(r0.rz_balance) ? fmtYi(r0.rz_balance) : "—";
    var arrow = "", dir = "";
    if (r.length > 1 && isNum(r0.rz_balance) && isNum(r[1].rz_balance)) {
      if (Number(r0.rz_balance) > Number(r[1].rz_balance)) { arrow = "↑"; dir = "kfp-up"; }
      else if (Number(r0.rz_balance) < Number(r[1].rz_balance)) { arrow = "↓"; dir = "kfp-down"; }
    }
    var net = isNum(r0.rz_net_buy) ? fmtNet(r0.rz_net_buy) : "—";
    // v11：去掉「融资融券」整行标题（两融只对两融标的存在，块本身已能区分）
    return '<div class="kfp-grid">' +
      cell("融资余额", bal + (arrow ? ' <b class="' + dir + '">' + arrow + "</b>" : ""),
           "", "融资余额（元→亿元）· 来源：通达信 F10 融资融券（stock_score rzrq，60 行取 8）") +
      cell("融资净买入", net, netCls(r0.rz_net_buy),
           "最新一期融资净买入额（元→亿元）· 来源：同上") +
      "</div>" +
      '<canvas class="kfp-rzrq-cv"></canvas>';
  }

  function render(d) {
    var el = panel();
    if (!el) return;
    // 非个股（ETF/LOF/基金等，F10 财务口径全空）：收起侧边栏，不占 316px 空壳
    if (d && !d.sector && !isNum(d.pe_ttm) && !isNum(d.pb_mrq) && !isNum(d.total_mcap)) {
      st.nonStock = true;
      el.style.display = "none";
      el.setAttribute("aria-hidden", "true");
      return;
    }
    var head = headHtml(d);
    if (!d) {
      st.sig = "";
      el.innerHTML = head + '<div class="kfp-empty">F10 数据暂不可用</div>';
      return;
    }
    // 防闪：内容签名（JSON 串）不变则只更新 asof（v2：perf/rzrq 入 sig；v3：perf_q/gdhs）
    var sig = JSON.stringify([d.sector, d.ipo_date, d.is_new, d.total_mcap, d.float_mcap,
                              d.pe_ttm, d.pe_pct, d.pb_mrq, d.pb_pct, d.holders, d.holder_report,
                              d.main_net_today, d.main_ratio_today, d.main_net_5d,
                              d.gd_plans, d.north, d.eps_forecast, d.perf, d.rzrq,
                              d.perf_q, d.gdhs]);
    if (sig === st.sig) {
      var tEl = el.querySelector(".kfp-time");
      if (tEl) { tEl.textContent = relAsof(d.asof); tEl.title = d.asof || ""; }
      return;
    }
    st.sig = sig;

    var ipo = fmtDate(d.ipo_date) + (d.is_new ? ' <b class="kfp-new">次新</b>' : "");
    var holders = fmtInt(d.holders) +
      (d.holder_report ? ' <i class="kfp-sub">' + fmtDate(d.holder_report) + "</i>" : "");
    var plans = (d.gd_plans || []);
    var latest = plans && plans.length ? plans[0] : null;

    var h = head;
    // v11（2026-10-20 · 11）：去分节标题，改「卡片块 + 间距」分区；PE/PB 各占整行 + 分位柱条。
    // ① 估值规模块：行业/上市/市值走 2 列网格；PE/PB 单独整行（含分位柱条）
    h += '<div class="kfp-sec">' +
      '<div class="kfp-grid">' +
      cell("行业", d.sector ? esc(d.sector) : "—", "", "行业板块 · 来源：通达信 F10 个股总评") +
      cell("上市日期", ipo, "", "上市日期；上市 ≤1 年标「次新」") +
      cell("总市值", fmtYi(d.total_mcap), "", "总市值（元→亿元）· 来源：通达信 F10 估值表 (ALIQMV)") +
      cell("流通市值", fmtYi(d.float_mcap), "", "流通市值（元→亿元）· 来源：通达信 F10 估值表 (AVGMVM)") +
      "</div>" +
      cellBar("PE(TTM)", isNum(d.pe_ttm) ? Number(d.pe_ttm).toFixed(2) : "—", d.pe_pct,
              "PE(TTM) 与历史分位 · 来源：通达信 F10 估值表") +
      cellBar("PB(MRQ)", isNum(d.pb_mrq) ? Number(d.pb_mrq).toFixed(2) : "—", d.pb_pct,
              "PB(MRQ) 与历史分位 · 来源：通达信 F10 估值表") +
      "</div>";
    // ② 业绩块（图内已有「亿」轴单位与季度标记，不再占一整行标题）
    h += '<div class="kfp-sec">' + perfBlock(d.perf_q) + "</div>";
    // ③ 资金块（股东户数移到独立块；无序列时退回单期文字）
    h += '<div class="kfp-sec"><div class="kfp-grid">' +
      cell("当日主力", fmtNet(d.main_net_today), netCls(d.main_net_today),
           "当日主力净额（挂单口径，超大单+大单买−卖）· 来源：eltdx 资金流 0x0ffc") +
      cell("主力占比", fmtRatio(d.main_ratio_today), netCls(d.main_ratio_today),
           "当日主力净占比 %（挂单口径）") +
      cell("5日主力", fmtNet(d.main_net_5d), netCls(d.main_net_5d),
           "近5日主力净额合计（挂单口径）") +
      (d.gdhs && d.gdhs.periods && d.gdhs.periods.length >= 2 ? "" :
        cell("股东户数", holders, "", "股东户数（最新一期，报告期口径）· 来源：eltdx finance_batch")) +
      "</div></div>";
    // ④ 股东户数块（季度序列柱状图 + 股价折线；无序列整块不出现）
    var gdHtml = gdhsBlock(d.gdhs, d.holders, d.holder_report);
    if (gdHtml) h += '<div class="kfp-sec">' + gdHtml + "</div>";
    // ⑤ 融资融券块（非两融标的/无数据整块不出现）
    var rzHtml = rzrqBlock(d.rzrq);
    if (rzHtml) h += '<div class="kfp-sec">' + rzHtml + "</div>";
    // ⑥ 股东与风险块（原「股东与风险」标题去掉，靠块间距 + 细分隔线区分）
    h += '<div class="kfp-sec">' +
      (latest ? planRow(latest) : '<div class="kfp-empty">增减持计划 — 无数据</div>') +
      northRow(d.north) +
      forecastRow(d.eps_forecast) +
      "</div>";
    el.innerHTML = h;
    // 图表重画（v4）：innerHTML 重排后 canvas 需重绘；数据挂到元素上供 resize 复画。
    // 融资融券：8 期余额 mini 折线
    var cv = el.querySelector(".kfp-rzrq-cv");
    if (cv && d.rzrq && d.rzrq.length) {
      cv.__rows = d.rzrq.slice(0, 8);
      drawRzrq(cv, cv.__rows);
    }
    // 业绩：12 季单季净利柱（左标尺 + 年度虚线 + 柱窄 + 柱上无字，数值走 title）
    var pcv = el.querySelector(".kfp-perf-cv");
    if (pcv && d.perf_q && d.perf_q.periods && d.perf_q.periods.length) {
      pcv.__periods = d.perf_q.periods.slice().reverse();   // 旧→新，时间轴左→右
      // v10：年度合计用后端 24 季聚合（years），使首年被展示窗口截断时也能画虚影
      pcv.__perfYears = d.perf_q.years || {};
      drawPerf(pcv, pcv.__periods, pcv.__perfYears);
      bindBarHover(pcv, pcv.__periods.length, function (i) {
        var x = pcv.__periods[i];
        if (!x) return "";
        return x.rq + " 单季净利 " + (isNum(x.net) ? Number(x.net).toFixed(2) + "亿" : "—") +
          "，同季同比 " + fmtRatio(x.yoy_net) +
          (isNum(x.rev_yoy) ? "，营收同比 " + fmtRatio(x.rev_yoy) : "") +
          (isNum(x.gross) ? "，毛利率 " + fmtPct(x.gross) : "");
      });
    }
    // 股东户数：柱=户数 + 折线=期末价（同区归一）
    var gcv = el.querySelector(".kfp-gd-cv");
    if (gcv && d.gdhs && d.gdhs.periods && d.gdhs.periods.length >= 2) {
      gcv.__periods = d.gdhs.periods.slice().reverse();
      drawGdhs(gcv, gcv.__periods);
      bindBarHover(gcv, gcv.__periods.length, function (i) {
        var x = gcv.__periods[i];
        if (!x) return "";
        return x.rq + " 股东户数 " + (isNum(x.holders) ? Number(x.holders).toLocaleString() : "—") +
          "，环比 " + fmtRatio(x.chg_pct) +
          (isNum(x.avg_hold) ? "，户均持股 " + Number(x.avg_hold).toFixed(0) + " 股" : "") +
          (isNum(x.close) ? "，期末价 " + Number(x.close).toFixed(2) : "");
      });
    }
  }

  function fetchBrief(force) {
    if (!st.code || st.busy) return;
    if (!force && st.at && (Date.now() - st.at) < FETCH_TTL) return;   // 20s 去抖
    st.busy = true;
    var my = ++st.seq, code = st.code;
    fetch("/api/f10_brief/" + encodeURIComponent(code), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (my === st.seq) { st.at = Date.now(); render(d); } })
      .catch(function () { if (my === st.seq) render(null); })
      .then(function () { st.busy = false; });
  }

  function apply() {
    var el = panel();
    if (!el) return;
    var show = !!(st.open && st.code && isDaily() && isStockCode(st.code) && !st.nonStock);
    el.style.display = show ? "flex" : "none";
    el.setAttribute("aria-hidden", show ? "false" : "true");
    if (show) fetchBrief(false);
  }

  // 当前代码以 DOM 为准（title 格式 = 名称 + 空格 + ts_code，kline_lc.js open() 写入）
  function syncCode() {
    var t = document.getElementById("klineTitle");
    var txt = (t && t.textContent) || "";
    var m = txt.match(/(\d{6}\.(?:SH|SZ|BJ))/);
    var code = m ? m[1] : null;
    var name = txt.replace(/\s*\d{6}\.(SH|SZ|BJ)\s*$/, "").trim();
    if (code && code !== st.code) {
      st.code = code;
      st.name = name;
      st.open = true;
      st.at = 0;             // 换票重取
      st.sig = "";
      st.nonStock = false;   // 换票重判是否个股
      apply();
    }
  }

  // 主题切换重绘（v5 · 2026-10-20 主人报「切主题不跟着变色」）：
  //   canvas 颜色在首绘时从 cssVar() 取当前主题色画进位图；data-theme 变化后若不重绘，
  //   像素仍是旧主题色（暗底浅字切亮底后浅字发白）。三张图的数据都在 render 里缓存到
  //   元素上（__periods / __rows），直接复调 draw 函数即可；色值每次重绘实时从 cssVar() 取，
  //   不缓存到模块变量。
  function redrawAll() {
    var el = panel();
    if (!el || el.style.display === "none") return false;
    var drew = false;
    var pcv = el.querySelector(".kfp-perf-cv");
    if (pcv && pcv.__periods) { drawPerf(pcv, pcv.__periods, pcv.__perfYears); drew = true; }
    var gcv = el.querySelector(".kfp-gd-cv");
    if (gcv && gcv.__periods) { drawGdhs(gcv, gcv.__periods); drew = true; }
    var rcv = el.querySelector(".kfp-rzrq-cv");
    if (rcv && rcv.__rows) { drawRzrq(rcv, rcv.__rows); drew = true; }
    return drew;
  }
  // 主题监听：独立于 title/周期观察器，只认 data-theme；rAF 合帧防抖（切主题会连写多个 CSS 变量）
  var themeRaf = 0;
  function watchTheme() {
    if (!window.MutationObserver || !document.documentElement || document.__f10ThemeHooked) return;
    document.__f10ThemeHooked = true;
    new MutationObserver(function () {
      if (themeRaf) return;
      themeRaf = (window.requestAnimationFrame || function (f) { return setTimeout(f, 16); })(
        function () { themeRaf = 0; try { redrawAll(); } catch (e) {} });
    }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function watchDom() {
    var title = document.getElementById("klineTitle");
    if (title && window.MutationObserver) {
      new MutationObserver(syncCode).observe(title, { childList: true, characterData: true, subtree: true });
    }
    watchTheme();
  }
  if (document.readyState !== "loading") watchDom();
  else document.addEventListener("DOMContentLoaded", watchDom);

  // 链式包 KLineApp.open/close：与 quote5 的包装叠加不冲突（新标志 __f10Hooked）
  function hook() {
    var app = window.KLineApp;
    if (!app || app.__f10Hooked) return !!app;
    var _open = app.open;
    app.open = function (code, name) {
      var r = _open.apply(this, arguments);
      st.code = code || null;
      st.name = name || "";
      st.open = !!code;
      st.at = 0;             // 换票立即取
      st.sig = "";
      st.nonStock = false;
      apply();
      return r;
    };
    if (typeof app.close === "function") {
      var _close = app.close;
      app.close = function () {
        var r = _close.apply(this, arguments);
        st.open = false;
        apply();
        return r;
      };
    }
    // 切周期：日线→其他档收起，其他档→日线重出（setMinutePeriod 内部也走 setPeriod）
    if (typeof app.setPeriod === "function") {
      var _setPeriod = app.setPeriod;
      app.setPeriod = function () {
        var r = _setPeriod.apply(this, arguments);
        apply();
        return r;
      };
    }
    app.__f10Hooked = true;
    return true;
  }

  if (!hook()) document.addEventListener("DOMContentLoaded", hook);
  var tries = 0;
  var t = setInterval(function () {
    if (hook() || ++tries > 40) clearInterval(t);
  }, 250);
  // 图表随卡片宽度重画（sig 未变不重排 DOM → 找现成 canvas 复画；canvas 必须处理 DPR）
  //   主题切换（data-theme）走 watchTheme 的 MutationObserver，同一套 draw 函数。
  window.addEventListener("resize", function () {
    var el = panel();
    if (!el || el.style.display === "none") return;
    var cv = el.querySelector(".kfp-rzrq-cv");
    if (cv && cv.__rows) drawRzrq(cv, cv.__rows);
    var pcv = el.querySelector(".kfp-perf-cv");
    if (pcv && pcv.__periods) drawPerf(pcv, pcv.__periods, pcv.__perfYears);
    var gcv = el.querySelector(".kfp-gd-cv");
    if (gcv && gcv.__periods) drawGdhs(gcv, gcv.__periods);
  });
  // 无头验收/排障探针：暴露三张图重绘与缓存状态
  window.__f10ThemeProbe = {
    redrawAll: redrawAll,
    cached: function () {
      var el = panel();
      if (!el) return null;
      return {
        theme: document.documentElement.getAttribute("data-theme"),
        perf: !!(el.querySelector(".kfp-perf-cv") || {}).__periods,
        gdhs: !!(el.querySelector(".kfp-gd-cv") || {}).__periods,
        rzrq: !!(el.querySelector(".kfp-rzrq-cv") || {}).__rows,
      };
    },
  };
})();
