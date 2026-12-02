/* ============================================================================
 * engine/web/kline_quote5.js — 弹窗 K 线外挂盘口卡（2026-10-19 · 01）
 * ----------------------------------------------------------------------------
 * 需求（主人）：把五档卡片挂到「弹出 K 线」卡片外面，显示买卖能量条、
 * 最近成交（3s 实时刷新）、现量、总量、外盘、内盘、换手、量比。
 * 布局：按知夏规格 v1（宽 288px；≥1720px 外挂到 .kbox 右侧，<1720 退回 .kbox 内右上浮层）。
 * 取数：GET /api/quote5/<ts_code>（后端 eltdx 0x0547 五档 + 0x0fc5 逐笔 + 换手/量比）。
 * 挂载：#kQuotePanel（#klineModal 下、.kbox 的兄弟节点）。
 * 显隐：period === "t"（分时）时显示；日/周/分钟档隐藏；关闭弹窗即停轮询。
 * 边界：只包 KLineApp.open / setPeriod / close 三个公开入口，不改其内部状态；
 *       接口失败或五档为空 → 「暂无盘口」，不补零、不编造。
 * ==========================================================================*/
(function () {
  "use strict";

  var PANEL_ID = "kQuotePanel";
  var POLL_MS = 3000;
  var MAX_TICKS = 30;
  var st = { code: null, period: null, open: false, timer: null, seq: 0, busy: false, sig: "" };

  function panel() { return document.getElementById(PANEL_ID); }
  function modal() { return document.getElementById("klineModal"); }
  function isNum(v) { return v !== null && v !== undefined && v !== "" && isFinite(Number(v)); }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function fmtPrice(p) { return isNum(p) ? Number(p).toFixed(2) : "—"; }
  function fmtVol(v) {
    if (!isNum(v) || Number(v) <= 0) return "—";
    var n = Number(v);                       // 单位=手
    if (n >= 1e8) return (n / 1e8).toFixed(2) + "亿";
    if (n >= 1e4) return (n / 1e4).toFixed(1) + "万";
    return String(Math.round(n));
  }
  function fmtPct(v) {
    if (!isNum(v)) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + n.toFixed(2) + "%";
  }
  function fmtSigned(v) {
    if (!isNum(v)) return "—";
    var n = Number(v);
    return (n > 0 ? "+" : "") + n.toFixed(2);
  }
  function priceCls(p, pre) {
    if (!isNum(p) || !isNum(pre) || !Number(pre)) return "kqp-flat";
    var v = Number(p), b = Number(pre);
    return v > b ? "kqp-up" : (v < b ? "kqp-down" : "kqp-flat");
  }
  // 最高/最低口径（主人 2026-10-19 定）：大于昨收=红，否则=绿（含相等）
  function hiLoCls(p, pre) {
    if (!isNum(p) || !isNum(pre) || !Number(pre)) return "kqp-down";
    return Number(p) > Number(pre) ? "kqp-up" : "kqp-down";
  }

  function barCls(p, pre) {
    var c = priceCls(p, pre);
    return c === "kqp-up" ? "up" : (c === "kqp-down" ? "down" : "flat");
  }

  function lvRow(label, lv, pre, maxv) {
    if (!lv || !isNum(lv.price)) return "";
    var pct = Math.max(2, Math.round((isNum(lv.vol) ? Number(lv.vol) : 0) / maxv * 100));
    // 2026-10-21 下单模块：盘口行带价/档位属性，点击由 kline_order.js 接管（同花顺口径：点卖档=买、点买档=卖）
    return '<div class="kqp-lv kqp-click" data-p="' + Number(lv.price).toFixed(3) + '" data-lv="' + esc(label) + '" title="点击按此价下单">' +
      '<span class="kqp-k">' + esc(label) + "</span>" +
      '<span class="kqp-p ' + priceCls(lv.price, pre) + '">' + fmtPrice(lv.price) + "</span>" +
      '<span class="kqp-track"><i class="kqp-bar ' + barCls(lv.price, pre) + '" style="width:' + pct + '%"></i></span>' +
      '<span class="kqp-v">' + fmtVol(lv.vol) + "</span></div>";
  }

  function cell(k, v, cls) {
    return '<div><span class="k">' + esc(k) + '</span><span class="v ' + (cls || "") + '">' + v + "</span></div>";
  }

  // 外盘/内盘：浅色能量柱（宽度 = 本方 / 内外盘合计）
  // 外盘/内盘：浅色能量柱（宽度=本方/内外盘合计）；数字保持默认色，不随柱染色
  function cellBar(k, v, cls, pct) {
    return '<div><span class="k">' + esc(k) + '</span><span class="v kqp-barcell" style="--w:' +
      pct + '%"><i class="' + cls + '"></i><b>' + v + "</b></span></div>";
  }

  function tickRows(ticks, pre) {
    if (!ticks || !ticks.length) return '<div class="kqp-empty">暂无成交</div>';
    var maxv = 1;
    ticks.forEach(function (t) { if (t && isNum(t.vol) && Number(t.vol) > maxv) maxv = Number(t.vol); });
    var out = "";
    for (var i = 0; i < ticks.length && i < MAX_TICKS; i++) {
      var t = ticks[i] || {};
      var side = String(t.side || "");
      var sl = side === "buy" ? ["B", "kqp-up"] :
               side === "sell" ? ["S", "kqp-down"] : ["·", "kqp-dim"];
      var big = isNum(t.vol) && Number(t.vol) >= maxv * 0.3 ? " big" : "";
      out += '<div class="kqp-tk">' +
        '<span class="t">' + esc(t.t || "") + "</span>" +
        '<span class="p ' + priceCls(t.price, pre) + '">' + fmtPrice(t.price) + "</span>" +
        '<span class="v' + big + '">' + fmtVol(t.vol) + "</span>" +
        '<span class="s ' + sl[1] + '">' + sl[0] + "</span>" +
        '<span class="n">' + (isNum(t.n) ? Math.round(Number(t.n)) : "—") + "</span></div>";
    }
    return out;
  }

  function render(d) {
    var el = panel();
    if (!el) return;
    var head = '<div class="kqp-head"><span class="kqp-title">盘口</span><span class="kqp-time">' +
               esc((d && d.quote_time) || "") + "</span></div>";
    if (!d || (!(d.asks || []).length && !(d.bids || []).length)) {
      st.sig = "";
      el.innerHTML = head + '<div class="kqp-empty">暂无盘口</div>';
      return;
    }
    // 防闪：内容签名不变时只更新时间戳
    var sig = JSON.stringify([d.asks, d.bids, d.stats, d.limit_up, d.limit_down,
                               d.high, d.low, d.last, d.pre_close, d.change_pct, d.ticks]);
    if (sig === st.sig) {
      var tEl = el.querySelector(".kqp-time");
      if (tEl) tEl.textContent = d.quote_time || "";
      return;
    }
    st.sig = sig;

    var pre = d.pre_close;
    var asks = d.asks || [], bids = d.bids || [];
    var maxv = 1;
    asks.concat(bids).forEach(function (lv) {
      if (lv && isNum(lv.vol) && Number(lv.vol) > maxv) maxv = Number(lv.vol);
    });

    var h = head;
    var pcls = priceCls(d.last, pre);
    h += '<div class="kqp-price"><span class="kqp-last ' + pcls + '">' + fmtPrice(d.last) + "</span>" +
         '<span class="kqp-chg ' + pcls + '">' + fmtSigned(d.change) + " " + fmtPct(d.change_pct) + "</span></div>";
    // 卖5 → 卖1
    for (var i = asks.length - 1; i >= 0; i--) h += lvRow("卖" + (i + 1), asks[i], pre, maxv);
    h += '<div class="kqp-hr"></div>';
    // 买1 → 买5
    for (var j = 0; j < bids.length; j++) h += lvRow("买" + (j + 1), bids[j], pre, maxv);
    h += '<div class="kqp-hr"></div>';

    // 指标网格：涨跌成对同排、量类成对同排（知夏规格）；价格类一律按昨收染色
    var s = d.stats || {};
    var vr = isNum(s.vol_ratio) ? Number(s.vol_ratio) : null;
    var outerN = isNum(s.outer) ? Number(s.outer) : 0;
    var innerN = isNum(s.inner) ? Number(s.inner) : 0;
    var oiSum = outerN + innerN;
    var outerPct = oiSum > 0 ? Math.round(outerN / oiSum * 100) : 0;
    h += '<div class="kqp-grid">' +
      cell("涨停", fmtPrice(d.limit_up), "kqp-up") + cell("跌停", fmtPrice(d.limit_down), "kqp-down") +
      cell("最高", fmtPrice(d.high), hiLoCls(d.high, pre)) + cell("最低", fmtPrice(d.low), hiLoCls(d.low, pre)) +
      cell("现量", fmtVol(s.now_vol), "") + cell("总量", fmtVol(s.total_vol), "") +
      cellBar("外盘", fmtVol(s.outer), "kqp-up", outerPct) +
      cellBar("内盘", fmtVol(s.inner), "kqp-down", oiSum > 0 ? 100 - outerPct : 0) +
      cell("量比", vr === null ? "—" : vr.toFixed(2), vr !== null && vr < 1 ? "kqp-warn" : "") +
      cell("换手", isNum(s.turnover) ? Number(s.turnover).toFixed(2) + "%" : "—", "") +
      "</div>";

    h += '<div class="kqp-hr"></div><div class="kqp-ticks">' +
         '<div class="kqp-tk-head"><span>时间</span><span style="text-align:right">价</span>' +
         '<span style="text-align:right">量</span><span style="text-align:center">向</span>' +
         '<span style="text-align:right">笔</span></div>' + tickRows(d.ticks, pre) + "</div>";
    el.innerHTML = h;
    fitTicks(el);
    drawProfile();          // 图表可能刚就绪：随行情刷新补画一次
  }

  // 按可用高度裁行：裁到整行，避免底部出现半行（未布局/无视口时 h=0，不裁）
  function fitTicks(el) {
    var box = el.querySelector(".kqp-ticks");
    if (!box) return;
    var h = box.clientHeight;
    if (!h) return;
    var head = box.querySelector(".kqp-tk-head");
    var avail = h - (head ? head.offsetHeight : 0);
    var rows = box.querySelectorAll(".kqp-tk");
    var fit = Math.max(1, Math.floor(avail / 18));
    for (var i = fit; i < rows.length; i++) rows[i].style.display = "none";
  }

  // ---- 价位成交量叠加（筹码峰样式，2026-10-19）----
  var PROFILE_MS = 20000;
  var prof = { data: null, timer: null, busy: false, seq: 0 };
  // 悬停：显示“光标时刻”的累计筹码（与日线筹码逻辑一致）
  var hover = { t: null, shown: null, data: null, cache: {}, seq: 0, timer: null };
  // 逐笔本地累计（2026-10-19）：一次拉取 /api/volume_ticks，光标移动纯本地重算
  var vt = { code: null, data: null, at: 0, busy: false, seq: 0 };
  var VT_TTL = 20000;
  var hoverRaf = 0;

  // 底部轴时刻 → 数据下标（_intraday_slots 口径：09:30=0 … 11:30=120、13:01=121 … 15:00=240）
  function dataIdxOf(hm) {
    var p = String(hm || "").split(":");
    if (p.length < 2) return null;
    var h = parseInt(p[0], 10), m = parseInt(p[1], 10);
    if (!isFinite(h) || !isFinite(m)) return null;
    var v = h * 60 + m;
    if (v <= 11 * 60 + 30) return Math.max(0, Math.min(120, v - (9 * 60 + 30)));
    if (v <= 13 * 60) return 121;                       // 13:00 逐笔归下午首根（13:01 那根）
    return Math.min(240, 121 + (v - (13 * 60 + 1)));
  }

  function loadTicks(force) {
    if (!st.code) return;
    if (!force && vt.code === st.code && vt.data && (Date.now() - vt.at) < VT_TTL) return;
    if (vt.busy) return;
    vt.busy = true;
    var my = ++vt.seq, code = st.code;
    fetch("/api/volume_ticks/" + encodeURIComponent(code), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d || my !== vt.seq || code !== st.code) return;
        vt.code = code; vt.data = d; vt.at = Date.now();
        if (hover.t) applyLocalHover(hover.t);          // 数据一到就补画当前悬停位
      })
      .catch(function () {})
      .then(function () { vt.busy = false; });
  }

  // 本地累计：把「分钟下标 ≤ 当前下标」的逐笔按价位聚合（与服务端 /api/volume_profile?until= 同口径）
  function localProfile(hm) {
    if (!vt.data || vt.code !== st.code) return null;
    var k = dataIdxOf(hm);
    if (k === null) return null;
    var rows = vt.data.rows || [], b = {}, total = 0, i, r;
    for (i = 0; i < rows.length; i++) {
      r = rows[i];
      if (r[0] > k) continue;
      b[r[1] / 1000] = (b[r[1] / 1000] || 0) + r[2];
      total += r[2];
    }
    var buckets = [], maxv = 0, pv, vv;
    for (var key in b) {
      if (!Object.prototype.hasOwnProperty.call(b, key)) continue;
      pv = Number(key); vv = b[key];
      buckets.push({ p: pv, v: vv });
      if (vv > maxv) maxv = vv;
    }
    buckets.sort(function (a, c) { return a.p - c.p; });
    return { code: st.code, buckets: buckets, max_v: maxv, total_v: total,
             pre_close: vt.data.pre_close, limit_up: vt.data.limit_up,
             limit_down: vt.data.limit_down, asof: vt.data.asof, source: "local:ticks" };
  }

  function applyLocalHover(hm) {
    var d = localProfile(hm);
    if (!d) return false;
    hover.data = d;
    hover.shown = hm;                   // 标注 == 底部轴时刻
    drawProfile();
    return true;
  }

  function ensureProfileCanvas(host) {
    var cv = document.getElementById("kProfileCanvas");
    if (!cv) {
      cv = document.createElement("canvas");
      cv.id = "kProfileCanvas";
      cv.style.cssText = "position:absolute;inset:0;z-index:2;pointer-events:none;";
      host.appendChild(cv);
    }
    return cv;
  }

  function drawProfile() {
    var host = document.getElementById("hq_minute");
    var data = hover.data || prof.data;
    if (!host || !data) return;
    var chart = host.JSChart;
    var c = chart && chart.JSChartContainer;
    var sub = c && c.Frame && c.Frame.SubFrame && c.Frame.SubFrame[0];
    var f = sub && sub.Frame;
    if (!f) return;
    var bd = null;
    try { bd = f.GetBorder ? f.GetBorder() : null; } catch (e) { bd = null; }
    if (!bd) return;
    var W = host.clientWidth, H = host.clientHeight;
    if (!W || !H) return;
    var max = Number(f.HorizontalMax), min = Number(f.HorizontalMin);
    // HQChart 内部坐标可能是设备像素（DPR/缩放）→ 按 ChartWidth/Height 比例换算到 CSS 像素，避免错位
    var sx = (bd.ChartWidth && W) ? W / Number(bd.ChartWidth) : 1;
    var sy = (bd.ChartHeight && H) ? H / Number(bd.ChartHeight) : 1;
    var top = Number(bd.Top) * sy, bottom = Number(bd.Bottom) * sy;
    var right = Number(bd.Right) * sx, left = Number(bd.Left) * sx;
    if (!(max > min) || !(bottom > top)) return;
    var dpr = window.devicePixelRatio || 1;
    var cv = ensureProfileCanvas(host);
    cv.width = Math.round(W * dpr);
    cv.height = Math.round(H * dpr);
    cv.style.width = W + "px";
    cv.style.height = H + "px";
    var g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    var pre = Number(data.pre_close) || 0;
    var barRight = right - 2;                          // 价格轴内侧（不挡百分比刻度），柱向左伸
    var maxBar = Math.min(120, Math.max(40, (right - left) * 0.22));
    var step = (bottom - top) / (max - min) * 0.01;    // 每 0.01 元对应像素
    var bh = Math.max(1, Math.min(4, step * 0.85));
    var maxv = data.max_v || 1;
    data.buckets.forEach(function (b) {
      var y = top + (max - b.p) / (max - min) * (bottom - top);
      if (y < top || y > bottom) return;
      var w = b.v / maxv * maxBar;
      g.fillStyle = pre && b.p > pre ? "rgba(255,91,91,.38)"
                  : pre && b.p < pre ? "rgba(53,201,127,.38)" : "rgba(150,160,180,.28)";
      g.fillRect(barRight - w, y - bh / 2, w, bh);
    });
    // 标注：当前筹码对应的时刻（全天 / 悬停分钟）；无成交（如盘前）时明确告知，避免像“坏了”
    try {
      var lbl = "筹码 " + (hover.data ? (hover.shown || hover.t || "") : "全天");
      if (!(data.buckets && data.buckets.length)) lbl = "筹码 — 暂无成交";
      g.font = "10px \"Microsoft YaHei UI\", system-ui, sans-serif";
      g.textAlign = "right";
      g.textBaseline = "top";
      g.fillStyle = "rgba(170,180,200,.95)";
      g.fillText(lbl, barRight, top + 2);
    } catch (e) {}
  }

  function hmOf(t) {
    var v = String(t || "");
    if (v.length < 4) return null;
    var hm = v.slice(0, 2) + ":" + v.slice(2, 4);
    if (hm < "09:30") hm = "09:30";
    if (hm > "15:00") hm = "15:00";
    return hm;
  }

  // ---- 底部时间轴的权威映射（2026-10-19 修正）------------------------------
  // 【根因】HQChart 分时图的 x 轴**不是**按数据点索引画的，而是按它自己的
  //   「分钟坐标槽表」g_MinuteCoordinateData / g_MinuteTimeStringData 画的：沪深(A股)
  //   = 243 槽 = 09:25(1) + 09:30–11:30(121) + 13:00–15:00(121)。
  //   而 /api/intraday 只给 241 根：**没有 09:25、也没有 13:00**
  //   （后端 _intraday_slots() 实测口径：下午首根是 13:01）。
  //   ⇒ 轴槽号 k 与数据下标 i 差 2：上午 k=i+1，下午 k=i+2。
  //   CursorIndex / GetXData / GetXFromIndex 全部工作在这套 243 槽的像素坐标里，
  //   所以「拿 CursorIndex 当数据下标」必然偏 1–2 分钟 —— 这才是「改成 floor 仍对不上」
  //   的真因（与 round/floor/ceil 无关：底部读数＝round(CursorIndex) 查槽表，
  //   数据第 floor/round 根则是另一条时间线，二者天生差 1–2 分钟）。
  // 【口径】底部轴为准 ⇒ 时刻只从**槽表**取：slot=round(CursorIndex)，time=AXIS_SLOTS[slot]。
  //   实测校准（jsdom 里真跑 hqchart 1.1.15928）：该式与库自己画在底部的十字线读数
  //   100% 相同（09:41/10:17/10:54/11:30/13:00/13:35/14:12/14:36 逐点核对）。
  var AXIS_SLOTS = (function () {
    var out = [925];                                     // 槽0：轴标签印的是 09:30，十字线读数 09:25
    var h, m, v;
    for (h = 9; h <= 11; h++) for (m = 0; m < 60; m++) { v = h * 100 + m; if (v >= 930 && v <= 1130) out.push(v); }
    for (h = 13; h <= 15; h++) for (m = 0; m < 60; m++) { v = h * 100 + m; if (v >= 1300 && v <= 1500) out.push(v); }
    return out;                                          // length = 243（与库 Count:243 一致）
  })();
  var AXIS_SLOT_MAX = AXIS_SLOTS.length - 1;             // 242

  // 槽号 → 'HH:MM'。槽0（09:25）归到 09:30：轴标签即 09:30，且数据首根也是 09:30。
  function axisTimeOfSlot(slot) {
    if (!(slot >= 0)) slot = 0;
    if (slot > AXIS_SLOT_MAX) slot = AXIS_SLOT_MAX;
    var s = String(AXIS_SLOTS[slot]);                    // 925 → "0925"（必须补足 4 位，hmOf 按 4 位切）
    while (s.length < 4) s = "0" + s;
    return hmOf(s);
  }

  function hoverTimeAt(host, ev) {
    var c = host.JSChart && host.JSChart.JSChartContainer;
    if (!c) return null;
    var r = host.getBoundingClientRect();
    var x = ev.clientX - r.left;
    var y = ev.clientY - r.top;
    var bd = null;
    try { bd = c.Frame.SubFrame[0].Frame.GetBorder(); } catch (e) { bd = null; }
    var arr = null;
    try { var m = c.GetMainData(); arr = m && m.Data; } catch (e2) { arr = null; }
    if (!bd || !arr || !arr.length) return null;
    // 库的 Frame 坐标是**设备像素**（ChartBorder 各值由 CSS 值 *= dpr 得来，鼠标事件也 *= dpr）
    // → 统一折成 CSS 像素再和 clientX 比，避免 125%/150% 缩放下整段错位。
    var dpr = window.devicePixelRatio || 1;
    var left = Number(bd.Left) / dpr;
    var leftEx = Number(bd.LeftEx) / dpr;
    var right = Number(bd.Right) / dpr;
    var rightEx = Number(bd.RightEx) / dpr;
    // 右侧百分比轴区域：按最后一根算（否则 CursorIndex 会掉回 0，筹码误跳到 09:30）
    if (x > right) return hmOf(arr[arr.length - 1].Time);
    // 左侧竞价区（LeftExtendWidth=240）：盘前，归首根
    if (x < leftEx) return hmOf(arr[0].Time);

    // 主路径：像素 → 槽号。与库 GetXFromIndex 同式：x = LeftEx + w*slot/(XPointCount-1)
    var w = rightEx - leftEx;
    var slot = null;
    if (w > 0) slot = Math.round((Math.min(rightEx, Math.max(leftEx, x)) - leftEx) / w * AXIS_SLOT_MAX);
    // 兜底：直接取库的 CursorIndex（本源就是同一套槽坐标），按库自己的 toFixed(0) 口径取整
    if (slot === null || !isFinite(slot)) {
      var ci = Number(c.CursorIndex);
      if (!isFinite(ci)) return null;
      slot = parseInt(Math.abs(ci).toFixed(0), 10);
    }
    return axisTimeOfSlot(slot);
  }

  function loadHover(hm) {
    if (!st.code) return;
    if (applyLocalHover(hm)) return;          // 本地累计：零网络往返
    if (hover.cache[hm]) {
      hover.data = hover.cache[hm];
      hover.shown = hm;                 // 标注只显示"这份数据真实对应的时刻"，避免标注先跑到请求前
      drawProfile();
      return;
    }
    var my = ++hover.seq;
    fetch("/api/volume_profile/" + encodeURIComponent(st.code) + "?until=" + encodeURIComponent(hm),
          { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        hover.cache[hm] = d;
        // 只认"仍是当前悬停时刻"的那次回包（防旧回包覆盖）
        if (hover.t === hm && my === hover.seq) {
          hover.data = d;
          hover.shown = hm;             // 标注 == 本次请求的 until == 底部轴时刻
          drawProfile();
        }
      })
      .catch(function () {});
  }

  function onHoverMove(ev) {
    if (!st.open || st.period !== "t") return;
    var host = ev.currentTarget;
    var hm = hoverTimeAt(host, ev);
    if (!hm || hm === hover.t) return;
    hover.t = hm;
    // 本地累计就绪：rAF 合帧直绘，无防抖、无网络
    if (vt.data && vt.code === st.code) {
      if (!hoverRaf) hoverRaf = window.requestAnimationFrame(function () {
        hoverRaf = 0;
        if (hover.t) applyLocalHover(hover.t);
      });
      return;
    }
    if (hover.timer) clearTimeout(hover.timer);
    hover.timer = setTimeout(function () { loadHover(hm); }, 120);
  }

  function onHoverLeave() {
    hover.t = null;
    hover.shown = null;
    hover.data = null;
    hover.cache = {};
    if (hoverRaf) { window.cancelAnimationFrame(hoverRaf); hoverRaf = 0; }
    if (hover.timer) { clearTimeout(hover.timer); hover.timer = null; }
    drawProfile();
  }

  function bindHover() {
    var host = document.getElementById("hq_minute");
    if (!host || host.__qpHoverBound) return;
    host.__qpHoverBound = true;
    host.addEventListener("mousemove", onHoverMove, { passive: true });
    host.addEventListener("mouseleave", onHoverLeave, { passive: true });
  }

  function refreshProfile() {
    if (document.hidden) return;                 // 后台标签页不轮询
    var m = modal();
    if (!m || m.style.display === "none") { stopProfile(); return; }
    if (!st.open || st.period !== "t" || !st.code) return;
    loadTicks();                                  // 逐笔缓存 20s 同步刷新（盘中累计跟着更新）
    if (prof.busy) return;
    prof.busy = true;
    var my = ++prof.seq;
    fetch("/api/volume_profile/" + encodeURIComponent(st.code), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (my === prof.seq) { prof.data = d; drawProfile(); } })
      .catch(function () {})
      .then(function () { prof.busy = false; });
  }

  function stopProfile() {
    if (prof.timer) { clearInterval(prof.timer); prof.timer = null; }
  }

  function stopTimer() {
    if (st.timer) { clearInterval(st.timer); st.timer = null; }
  }

  function refresh() {
    if (document.hidden) return;                 // 后台标签页不轮询
    if (!st.open || st.period !== "t" || !st.code) return;
    if (st.busy) return;
    var m = modal();
    if (!m || m.style.display === "none") { stopTimer(); return; }
    st.busy = true;
    var my = ++st.seq;
    fetch("/api/quote5/" + encodeURIComponent(st.code), { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) { if (my === st.seq) { render(d); drawProfile(); } })
      .catch(function () { if (my === st.seq) render(null); })
      .then(function () { st.busy = false; });
  }

  function apply() {
    var el = panel();
    if (!el) return;
    var show = !!(st.open && st.period === "t" && st.code);
    el.style.display = show ? "flex" : "none";
    el.setAttribute("aria-hidden", show ? "false" : "true");
    var m = modal();
    if (m) {
      m.classList.toggle("panel-on", show);
      // .kbox 宽度变了（让位/还原）→ 通知图表重算尺寸
      setTimeout(function () { try { window.dispatchEvent(new Event("resize")); } catch (e) {} }, 60);
    }
    if (show) {
      if (!el.innerHTML) {
        // 首次拉取前的占位：不留下一个空盒子（行情源拥塞时尤其明显）
        el.innerHTML = '<div class="kqp-head"><span class="kqp-title">盘口</span>' +
          '<span class="kqp-time">加载中…</span></div><div class="kqp-empty">获取五档…</div>';
      }
      refresh();
      refreshProfile();
      loadTicks();
      setTimeout(drawProfile, 1200);
      if (!st.timer) st.timer = setInterval(refresh, POLL_MS);
      if (!prof.timer) prof.timer = setInterval(refreshProfile, PROFILE_MS);
    } else {
      stopTimer();
      stopProfile();
      hover.t = null; hover.shown = null; hover.data = null; hover.cache = {};
      var cv = document.getElementById("kProfileCanvas");
      if (cv && cv.getContext) cv.getContext("2d").clearRect(0, 0, cv.width, cv.height);
    }
  }

  // 当前代码/周期以 DOM 为准：KLineApp 内部翻页（navList）走闭包 open，拦不到
  function codeFromTitle() {
    var t = document.getElementById("klineTitle");
    var m = (t && t.textContent || "").match(/(\d{6}\.(?:SH|SZ|BJ))/);
    return m ? m[1] : null;
  }
  function periodFromDom() {
    var on = document.querySelector("#klineModal button[data-period].on");
    if (on && on.dataset) return on.dataset.period;
    var pill = document.getElementById("kMinPill");
    if (pill && pill.classList.contains("on")) return "m";
    return null;
  }
  function syncFromDom() {
    var m = modal();
    if (!m || m.style.display === "none") return;
    var code = codeFromTitle();
    if (code && code !== st.code) {
      st.code = code; st.open = true; st.sig = ""; prof.data = null;
      vt.code = null; vt.data = null;
      hover.t = null; hover.shown = null; hover.data = null; hover.cache = {};
      refresh(); refreshProfile(); loadTicks();
      setTimeout(drawProfile, 500);
    }
    var p = periodFromDom();
    if (p && p !== st.period) { st.period = p; apply(); }
  }
  // 事件钩子：标题变化（换票）/周期按钮 class 变化 → 立即同步，不做轮询
  function watchDom() {
    var title = document.getElementById("klineTitle");
    if (title && window.MutationObserver) {
      new MutationObserver(function () { syncFromDom(); })
        .observe(title, { childList: true, characterData: true, subtree: true });
    }
    var head = document.querySelector("#klineModal .khead");
    if (head && window.MutationObserver) {
      new MutationObserver(function () { syncFromDom(); })
        .observe(head, { attributes: true, attributeFilter: ["class"], subtree: true });
    }
  }
  if (document.readyState !== "loading") { watchDom(); bindHover(); }
  else document.addEventListener("DOMContentLoaded", function () { watchDom(); bindHover(); });

  function hook() {
    var app = window.KLineApp;
    if (!app || app.__quotePanelHooked) return !!app;
    var _open = app.open, _setPeriod = app.setPeriod, _close = app.close;
    app.open = function (code, name, list) {
      var r = _open.apply(this, arguments);
      st.code = code || null;
      st.open = !!code;
      st.period = "d";
      apply();
      return r;
    };
    app.setPeriod = function (p) {
      var r = _setPeriod.apply(this, arguments);
      if (p) st.period = p;
      apply();
      return r;
    };
    if (typeof _close === "function") {
      app.close = function () {
        var r = _close.apply(this, arguments);
        st.open = false;
        apply();
        return r;
      };
    }
    app.__quotePanelHooked = true;
    return true;
  }

  if (!hook()) document.addEventListener("DOMContentLoaded", hook);
  window.addEventListener("resize", function () { setTimeout(drawProfile, 120); });
  // 探针（无头验收/排障用）：暴露「像素→底部轴时刻」纯映射，便于逐点核对
  window.__kpProbe = {
    hoverTimeAt: function (clientX, clientY) {
      var host = document.getElementById("hq_minute");
      if (!host) return null;
      return hoverTimeAt(host, { clientX: clientX, clientY: clientY });
    },
    axisTimeOfSlot: axisTimeOfSlot,
    slots: function () { return AXIS_SLOTS.slice(); },
    localProfile: function (hm) { return localProfile(hm); },
    dataIdxOf: dataIdxOf,
    hasTicks: function () { return !!(vt.data && vt.code === st.code); },
    // 当前筹码标注（无头验收用）：t=光标分钟、shown=画出来/标注的时刻
    hoverShown: function () { return { t: hover.t, shown: hover.shown, hasTicks: !!(vt.data && vt.code === st.code) }; },
  };
  var tries = 0;
  var t = setInterval(function () {
    if (hook() || ++tries > 40) clearInterval(t);
  }, 250);
})();
