/* ============================================================================
 * engine/web/kline_lc.js — 生产 K 线弹窗 · Lightweight Charts v5 实现
 * ----------------------------------------------------------------------------
 * 项目：B 项目（用 LC v5 替换生产 K 线弹窗）
 *   · B1（2026-10-06）：抽出模块、替换 script#kline-app、日/周/分时跑通、契约全保。
 *   · B2（2026-10-06）：加 tckx 增强（指标 ▾ / 工具 ▾ 下拉；主图 默认均线/MA/MA·B组/布林带；
 *     副图 成交额/活跃市值/KDJ/砖形图/MACD/RSI 开关+排序；筹码/划线/价格范围/复权事件）。
 * 代码来源：engine/web/kline_tzkx.html（LC v5 复刻页）。
 * 契约正本：OH-Works/方案-LCv5替换生产K线弹窗-v1.md §1；交接：
 *   OH-Works/临时文件/LCv5替换生产弹窗_交接_20261005.md
 *
 * 口径：数据全来自同源后端，前端零查询。
 *   · 日/周/分钟线：GET /api/kline/{code}?period=d|w|m1|m5|m15|m30|m60&limit=240
 *       [&refresh=1][&before=YYYYMMDD]
 *     （2026-10-12 分钟周期接入：m1/m5/m15/m30/m60 走**同一条蜡烛链**——setPeriod → load →
 *      draw()/renderDaily()；分时 t 仍走 /api/intraday_multi 独立链。before 翻页语义同日/周。）
 *   · 分时：  GET /api/intraday_multi/{code}?days=5[&end=D][&after=D]
 *   · 买卖点：GET /api/trades/{code}?days=60
 *   · 复权事件：GET /api/kline/{code}/xdxr
 *   · 面板持久化：localStorage(kline_lc_settings_v1) + GET/PUT /api/kline-indicator-settings
 *     （后端为单文件 doc，本模块只读写 doc.kline_lc 键，读改写保全其他键）
 *     · tools.paneRatios（副图窗高比例）自 2026-10-12 起**按周期隔离**：结构为
 *       { d, w, t, m1, m5, m15, m30, m60 }（键取 cur.period ∈ PERIOD_KEYS）。
 *       分钟档**必须同步扩键**（2026-10-12 二次扩）：新周期若共用 d/w 的键，
 *       拖一次分隔条就把日/周高度改掉——即当日刚修的「按周期隔离」bug 原样重演。
 *       旧版为「单一数组」（d/w/t 共用，任一周期拖动即覆盖另两周期）；读侧自动迁移，
 *       口径见 migratePaneRatios()：旧数组同时赋给 d 与 w，t 与各分钟档留空
 *       （分时/分钟窗数与日/周不同，强套旧占比会错位）。
 * 时间约定：LC v5 的 time 用 **UTC 秒**。生产纯函数 toTs/toTsMinute 返回本地毫秒，
 *   本模块经 lcTime() 把「本地墙钟」重编码为 UTC 秒 → LC 轴/十字线显示正确本地日期时间。
 *
 * 回退：index.html 的旧 script#kline-app 仅被置为不执行（type="text/plain"）；
 *   删除本文件 + 恢复旧块 type 即回退；整包回退见 index.html.bak-20261005-preLC。
 * ==========================================================================*/
(function () {
  "use strict";

  var LC = (typeof window !== "undefined") ? window.LightweightCharts : null;
  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  if (!LC || typeof LC.createChart !== "function") {
    if (typeof console !== "undefined") console.warn("[kline_lc] LightweightCharts v5 未加载");
    return;
  }

  // ================= 常量（口径沿用生产 script#kline-app） =================
  var FETCH_LIMIT = 240, VISIBLE_BARS = 60, REFRESH_MS = 30000, TRADES_DAYS = 60;
  var INTRADAY_DAYS = 5, INTRADAY_FWD_DAYS = 3;
  var PERIOD_CN = { d: "日线", t: "分时", w: "周线" };
  // 2026-10-12 分钟周期接入：PERIOD_KEYS 扩到全周期（m1/m5 原已在册，本次补 m15/m30/m60）。
  //   键序 = 药丸下拉的展示顺序（长周期在前）。setPeriod 白名单 / paneRatios 键域 / 视口 _view
  //   键域全部由本数组派生 → 加档只需改这里 + index.html 的 DOM。
  var PERIOD_KEYS = ["d", "t", "w", "m1", "m5", "m15", "m30", "m60"];
  // 分钟档（走蜡烛链的分钟周期；不含分时 t）。渲染分支判定一律用 MINUTE_KEYS.indexOf：
  //   · 是分钟档 → draw() 蜡烛链 + before 左拖翻页；
  //   · 是 t      → drawIntraday() 分时链（独立 intradayLoadLeft/Right）。
  var MINUTE_KEYS = ["m1", "m5", "m15", "m30", "m60"];
  // 分钟档中文名（药丸左半显示当前档，如「15分」）
  var MINUTE_CN = { m1: "1分", m5: "5分", m15: "15分", m30: "30分", m60: "60分" };
  // 分钟档下拉顺序（长 → 短，与主人给的选项序一致：60/30/15/5/1）
  var MINUTE_PICK = ["m60", "m30", "m15", "m5", "m1"];
  // 「蜡烛链」周期判定 = 日 / 周 / 全部分钟档（分时 t 不在内，走 drawIntraday 独立链）。
  //   用途：① draw() 分支（禁把分钟档送进分时分支）；② 十字线/tooltip/图例放行；
  //        ③ loadMoreLeft 与 range 触发的 before 翻页放行（分钟档语义同日/周，后端已通）。
  function isMinute(p) { return MINUTE_KEYS.indexOf(p) >= 0; }
  function isCandlePeriod(p) { return p === "d" || p === "w" || isMinute(p); }
  // 板块/概念指数码（THS .TI，2026-10-19）：走 /api/kline 指数分支（日/周），无分钟/分时。
  function isIndexCode(code) { return /\.TI$/i.test(String(code == null ? "" : code).trim()); }
  var SUBIND_CN = { amv: "活跃市值", macd: "MACD", kdj: "KDJ" };
  var SUBIND_KEYS = ["amv", "macd", "kdj"];

  // ================= 纯函数区（沿用生产口径，毫秒时间戳） =================
  function toTs(t) {
    if (t == null) return null;
    var s = String(t).replace(/\D/g, "");
    if (s.length < 8) return null;
    var y = +s.slice(0, 4), mo = +s.slice(4, 6) - 1, d = +s.slice(6, 8);
    var h = s.length >= 12 ? +s.slice(8, 10) : 0;
    var mi = s.length >= 12 ? +s.slice(10, 12) : 0;
    var dt = new Date(y, mo, d, h, mi);
    return isNaN(dt.getTime()) ? null : dt.getTime();
  }
  function toKLineData(bars) {
    var out = [], mfr = (typeof mfByDay !== "undefined" && mfByDay) ? mfByDay : {};
    if (!Array.isArray(bars)) return [];
    var out = [];
    for (var i = 0; i < bars.length; i++) {
      var b = bars[i];
      if (!b) continue;
      var ts = toTs(b.t);
      if (ts == null) continue;
      var num = function (x) { return (x == null || isNaN(+x)) ? 0 : +x; };
      var nul = function (x) { return (x == null || isNaN(+x)) ? null : +x; };
      out.push({
        timestamp: ts,
        open: num(b.o), high: num(b.h), low: num(b.l), close: num(b.c),
        volume: num(b.v),
        yellow: nul(b.yellow), white: nul(b.white),
        amv: nul(b.amv), amvMa: nul(b.amvMa), amvWhite: nul(b.amvWhite),
        amount: nul(b.amount), turnover: nul(b.turnover), amp: nul(b.amp), chg: nul(b.chg),
        mf: mfr[String(b.t).replace(/\D/g, "").slice(0, 8)] || null,
        t8: String(b.t)
      });
    }
    out.sort(function (a, b) { return a.timestamp - b.timestamp; });
    // 主力动向展平（2026-10-16）：副图构建/数据守卫统一读 b.mfMain / b.mfBuy（与 amv 同风格）
    out.forEach(function (r) {
      var m = r.mf;
      r.mfMain = m ? m.mfMain : null; r.mfBuy = m ? m.mfBuy : null;
      r.mfZc = m ? m.mfZc : null; r.mfZlt = m ? m.mfZlt : null; r.mfQ = m ? m.mfQ : null;
    });
    return out;
  }
  function yellowWhiteCalc(dataList) {
    return (dataList || []).map(function (k) {
      var r = {};
      if (k && k.yellow != null) r.yellow = k.yellow;
      if (k && k.white != null) r.white = k.white;
      return r;
    });
  }
  function amvCalc(dataList) {
    return (dataList || []).map(function (k) {
      var r = {};
      if (k && k.amv != null) r.amv = k.amv;
      if (k && k.amvMa != null) r.amvMa = k.amvMa;
      if (k && k.amvWhite != null) r.amvWhite = k.amvWhite;
      return r;
    });
  }
  function sectorToKLineData(bars, amvDoc) {
    if (!Array.isArray(bars)) return [];
    var amvByDay = {}, maByDay = {};
    if (amvDoc && Array.isArray(amvDoc.dates)) {
      for (var i = 0; i < amvDoc.dates.length; i++) {
        var d8 = String(amvDoc.dates[i]).replace(/\D/g, "");
        if (d8.length !== 8) continue;
        if (Array.isArray(amvDoc.amv)) amvByDay[d8] = amvDoc.amv[i];
        if (Array.isArray(amvDoc.ma)) maByDay[d8] = amvDoc.ma[i];
      }
    }
    var out = [];
    for (var j = 0; j < bars.length; j++) {
      var b = bars[j];
      if (!b) continue;
      var ts = toTs(b.t);
      if (ts == null) continue;
      var num = function (x) { return (x == null || isNaN(+x)) ? 0 : +x; };
      var nul = function (x) { return (x == null || isNaN(+x)) ? null : +x; };
      var dd = String(b.t).replace(/\D/g, "").slice(0, 8);
      out.push({ timestamp: ts, open: num(b.o), high: num(b.h), low: num(b.l), close: num(b.c), volume: num(b.v),
        amv: nul(amvByDay[dd]), amvMa: nul(maByDay[dd]), yellow: nul(b.yellow), white: nul(b.white) });
    }
    out.sort(function (a, b) { return a.timestamp - b.timestamp; });
    return out;
  }
  var RETURN_HEX = { up: "#ff5b5b", down: "#35c97f", neutral: "#888888", grid: "#26324a", line1: "#ffd166", line2: "#4da3ff", white: "#ffffff", tag: "#26324a", card: "#171e2e", dim: "#8fa1c0", bandBull: "rgba(255,91,91,0.12)", bandLean: "rgba(255,200,87,0.12)",
    // 2026-10-16（主人：主力动向的“橙”实际渲染成咖啡色）：真橙 **单一集中定义**（不散落）。
    //   主源 = 语义 token `--mf-orange`（在 themes.css / index.html 主题层每块各给值，深/浅主题均成立）；
    //   本常量仅作 CSS 变量取不到时的兑底（如单测 stub、JS 直跑），值同深色主题。
    mfOrange: "#ff8c1a",
    // 2026-10-16（主人：橙与红同色系相邻、叠在红柱上分不出）：主买细柱改**亮黄**，同为集中定义。
    //   主源 = 语义 token `--mf-yellow`（深色亮黄 / 浅色深金，白底不糊）；本常量仅作兑底。
    mfYellow: "#ffd400",
    // 2026-11-02 动能K 染色：信号柱色照通达信原式（COLOR3D3DFF 按 BBGGRR 解 = #FF3D3D）。
    dnMark: "#FF3D3D",
    // 2026-11-02 成交额副图（照主人给的「成交量分析副图」公式）：五色均从 COLORxxxxxx 按 BBGGRR 解出。
    amtRed: "#FF3D3D",      // COLOR3D3DFF 普通阳 / 假阳真阴柱体
    amtGreen: "#0ACC5A",    // COLOR5ACC0A 普通阴 / 假阴真阳柱体
    amtGold: "#F5D143",     // COLOR43D1F5 涨停（空心）
    amtPurple: "#994EE5",   // COLORE54E99 跌停（实心）
    amtGray: "#E6E6E6" };   // COLORE6E6E6 平盘 / 半量标记
  var PALETTE_SPEC = [
    ["up", "--up", RETURN_HEX.up], ["down", "--down", RETURN_HEX.down], ["neutral", "--line", RETURN_HEX.neutral],
    ["grid", "--line-soft", RETURN_HEX.grid], ["line1", "--warn", RETURN_HEX.line1], ["line2", "--accent", RETURN_HEX.line2],
    ["white", "--fg", RETURN_HEX.white], ["tag", "--card2", RETURN_HEX.tag], ["card", "--card", RETURN_HEX.card], ["dim", "--dim", RETURN_HEX.dim],
    ["bandBull", "--up-bg", RETURN_HEX.bandBull], ["bandLean", "--warn-bg", RETURN_HEX.bandLean],
    // 2026-11-08 多空背景带 v2（逐日光柱）：三层各一色。**层级靠色相区分、多空强弱靠柱高**，
    //   所以这三个色不进涨跌语义（--up/--down），单独一组 token；各主题在 themes.css 内各自给值。
    ["bgStock", "--bg-layer-stock", "#ffc46e"], ["bgL3", "--bg-layer-l3", "#a882ff"], ["bgL2", "--bg-layer-l2", "#6eafff"],
    ["mfOrange", "--mf-orange", RETURN_HEX.mfOrange],   // 2026-10-16：主力动向图例数值（占成交/占流通/Q）专用真橙
    ["mfYellow", "--mf-yellow", RETURN_HEX.mfYellow],   // 2026-10-16：主买细柱（图元）专用亮黄（叠在红柱上可辨）
    ["dnMark", "--dn-mark", RETURN_HEX.dnMark],         // 2026-11-02 动能K 染色：信号日覆盖柱
    ["amtRed", "--amt-red", RETURN_HEX.amtRed],         // 2026-11-02 成交额副图五色
    ["amtGreen", "--amt-green", RETURN_HEX.amtGreen],
    ["amtGold", "--amt-gold", RETURN_HEX.amtGold],
    ["amtPurple", "--amt-purple", RETURN_HEX.amtPurple],
    ["amtGray", "--amt-gray", RETURN_HEX.amtGray]
  ];
  function resolveCssVar(name, style) {
    if (!name) return null;
    var st = style;
    if (!st) {
      if (typeof document === "undefined" || !document.documentElement) return null;
      var g = (typeof window !== "undefined" && window.getComputedStyle) || null;
      if (!g) return null;
      try { st = g(document.documentElement); } catch (e) { return null; }
    }
    var v = "";
    try { v = st.getPropertyValue(name) || ""; } catch (e) { return null; }
    v = String(v).trim();
    if (!v) return null;
    var seen = {};
    for (var i = 0; i < 10; i++) {
      var m = /^var\(\s*(--[\w-]+)\s*(?:,([\s\S]*))?\)$/.exec(v);
      if (!m) break;
      var ref = m[1], fb = (m[2] || "").trim();
      if (seen[ref]) return null;
      seen[ref] = 1;
      if (m[1] === name && !fb) return null;
      var nv = "";
      try { nv = st.getPropertyValue(ref) || ""; } catch (e) { nv = ""; }
      nv = String(nv).trim();
      v = nv || fb;
      if (!v) return null;
    }
    if (v.indexOf("var(") >= 0) return null;
    var ok = /^#([0-9a-f]{3,8})$/i.test(v) || /^(rgb|rgba|hsl|hsla)\(/i.test(v) || /^[a-z]+$/i.test(v);
    return ok ? v : null;
  }
  // 颜色 alpha 折半（2026-10-07 主人：多空背景带太深，降一半）
  function halfAlpha(c) {
    var s = String(c == null ? "" : c).trim();
    var m = /^rgba?\(([^)]+)\)$/i.exec(s);
    if (m) {
      var p = m[1].split(",");
      var a = p.length > 3 ? parseFloat(p[3]) : 1;
      if (!isFinite(a)) a = 1;
      return "rgba(" + p[0].trim() + "," + p[1].trim() + "," + p[2].trim() + "," + (a * 0.5) + ")";
    }
    var h = /^#([0-9a-f]{6})$/i.exec(s);
    if (h) {
      var n = parseInt(h[1], 16);
      return "rgba(" + ((n >> 16) & 255) + "," + ((n >> 8) & 255) + "," + (n & 255) + ",0.5)";
    }
    return c;
  }
  // 副图柱体不透明度（2026-10-30 主人：成交额阴线柱与主力资金柱统一到 70%）
  //   为什么是常量不是设置项：主人只定了一个值、没提可调；将来要进指标面板再迁到 DEFAULTS.sub。
  var SUB_BAR_ALPHA = 0.7;
  function palette(styleGetter) {
    var out = {};
    for (var i = 0; i < PALETTE_SPEC.length; i++) {
      var item = PALETTE_SPEC[i];
      var v = null;
      try { v = resolveCssVar(item[1], styleGetter); } catch (e) { v = null; }
      out[item[0]] = v || item[2];
    }
    out.bandBull = halfAlpha(out.bandBull);   // 背景带浓度 = 主题色 × 0.5
    out.bandLean = halfAlpha(out.bandLean);
    return out;
  }
  function toTsMinute(date8, hhmm) {
    var d = String(date8 || "").replace(/\D/g, "");
    var t = String(hhmm || "").replace(/\D/g, "");
    if (d.length !== 8 || t.length < 4) return null;
    var y = +d.slice(0, 4), mo = +d.slice(4, 6) - 1, da = +d.slice(6, 8);
    var h = +t.slice(0, 2), mi = +t.slice(2, 4);
    var se = (t.length >= 6) ? +t.slice(4, 6) : 0;   // 秒级（2026-10-12 竞价秒级直铺）
    if (h > 23 || mi > 59 || se > 59 || mo < 0 || mo > 11 || da < 1 || da > 31) return null;
    var dt = new Date(y, mo, da, h, mi, se);
    return isNaN(dt.getTime()) ? null : dt.getTime();
  }
  function intradayToKLineData(payload, date8) {
    var p = (payload && typeof payload === "object") ? payload : {};
    var pts = Array.isArray(p.points) ? p.points : [];
    var out = [];
    var prevC = Number(p.prev_close);
    if (!isFinite(prevC) || prevC <= 0) prevC = null;
    var dayPc = prevC;
    // 集合竞价段（2026-10-12 主人需求：分时图含竞价，对照通达信）：**槽位合成时间轴**。
    //   通达信形态=竞价段与连续段同轴等宽延续，真实时间轴做不到（10 分钟竞价只占全天 3%）
    //   ⇒ 每点一个槽位：竞价快照降采样后占前段槽位，连续段占后段槽位；真实时刻存 t8 供
    //   十字线显示。均价线竞价段不画（VWAP 从连续竞价起算）。
    var auction = Array.isArray(p.auction) ? p.auction : [];
    var sorted = [];
    for (var ai = 0; ai < auction.length; ai++) {
      var ap = auction[ai];
      if (!ap) continue;
      var digits = String(ap.t || "").replace(/\D/g, "");
      var ats = toTsMinute(date8, digits.slice(8, 14) || digits);
      if (ats == null) continue;
      var apc = Number(ap.price);
      if (!isFinite(apc) || apc <= 0) continue;
      var um = (ap.unmatched != null && isFinite(+ap.unmatched) && +ap.unmatched > 0) ? +ap.unmatched : 0;
      var ud = (ap.un_dir != null) ? +ap.un_dir : 0;
      sorted.push({ ts: ats, t8: digits, c: apc, a: null, v: Number(ap.volume) || 0, am: Number(ap.amount), au: 1, um: um, ud: ud });
    }
    for (var i = 0; i < pts.length; i++) {
      var pt = pts[i];
      if (!pt) continue;
      var ts = toTsMinute(date8, pt.t);
      if (ts == null) continue;
      var c = Number(pt.close);
      if (!isFinite(c)) continue;
      var a = Number(pt.avg);
      sorted.push({ ts: ts, t8: String(pt.t).replace(/\D/g, ""), c: c, a: a, v: Number(pt.volume) || 0, am: Number(pt.amount) });
    }
    sorted.sort(function (x, y) { return x.ts - y.ts; });
    // 竞价快照降采样（通达信竞价段约 75 柱宽）：秒级快照可能 >75 条（150+），
    //   每隔 ceil(n/75) 取一条（保留末条=09:25 锚），避免竞价段占用过宽。
    var auPts = sorted.filter(function (s) { return s.au; });
    var contPts = sorted.filter(function (s) { return !s.au; });
    if (auPts.length > 75) {
      var stride = Math.ceil(auPts.length / 75);
      var kept = [];
      for (var si = 0; si < auPts.length; si += stride) kept.push(auPts[si]);
      if (kept[kept.length - 1] !== auPts[auPts.length - 1]) kept.push(auPts[auPts.length - 1]);   // 保留 09:25 锚
      auPts = kept;
    }
    sorted = auPts.concat(contPts);
    // 槽位时间轴：槽 i 的 timestamp = date8 09:00 + i 分钟（等距；相邻槽永不重复）；
    //   真实时刻存 t8（十字线/tooltip 取真实时间）。槽位对 LC 是普通分钟戳 → 等宽柱。
    var base = toTsMinute(date8, "0900");
    for (var k = 0; k < sorted.length; k++) {
      var s = sorted[k];
      s.ts = base + k * 60000;   // 重编槽位
      var o = (prevC != null && isFinite(prevC)) ? prevC : s.c;
      out.push({ timestamp: s.ts, t8: s.t8, open: o, high: s.c, low: s.c, close: s.c, volume: s.v, avg: isFinite(s.a) ? s.a : null, amount: isFinite(s.am) ? s.am : null, pc: dayPc, auction: !!s.au, unmatched: s.um > 0 ? s.um : null, unDir: s.au ? (s.ud || 0) : null });
      prevC = s.c;
    }
    return out;
  }
  function intradayDaysToKLineData(payload) {
    var p = (payload && typeof payload === "object") ? payload : {};
    var days = Array.isArray(p.days) ? p.days : [];
    var out = [];
    for (var di = 0; di < days.length; di++) {
      var day = days[di];
      if (!day || !Array.isArray(day.points)) continue;
      var date8 = day.date ? String(day.date) : null;
      if (!date8) continue;
      var prevC = Number(day.prev_close);
      if (!isFinite(prevC) || prevC <= 0) prevC = null;
      var dayPc = prevC;
      var sorted = [];
      for (var i = 0; i < day.points.length; i++) {
        var pt = day.points[i];
        if (!pt) continue;
        var ts = toTsMinute(date8, pt.t);
        if (ts == null) continue;
        var c = Number(pt.close);
        if (!isFinite(c)) continue;
        var a = Number(pt.avg);
        sorted.push({ ts: ts, c: c, a: a, v: Number(pt.volume) || 0, am: Number(pt.amount) });
      }
      sorted.sort(function (x, y) { return x.ts - y.ts; });
      for (var k = 0; k < sorted.length; k++) {
        var s = sorted[k];
        var o = (prevC != null && isFinite(prevC)) ? prevC : s.c;
        out.push({ timestamp: s.ts, open: o, high: s.c, low: s.c, close: s.c, volume: s.v, avg: isFinite(s.a) ? s.a : null, amount: isFinite(s.am) ? s.am : null, pc: dayPc, day: date8 });
        prevC = s.c;
      }
    }
    return out;
  }
  function avgLineCalc(dataList) {
    return (dataList || []).map(function (k) { return (k && k.avg != null) ? { avg: k.avg } : {}; });
  }
  function buildTradeMarkers(points, opts) {
    var o = (opts && typeof opts === "object") ? opts : {};
    var mode = o.mode || "day";
    var date8 = o.date8 || null;
    var barIndexByTs = o.barIndexByTs || null;
    var pal = o.pal || {};
    var withBS = o.showBS !== false;
    var withCost = !!o.showCost;
    var cost = o.cost || { paper: null, live: null };
    var out = { markers: [], costLines: [] };
    if (!Array.isArray(points)) return out;
    if (withBS) {
      for (var i = 0; i < points.length; i++) {
        var pt = points[i];
        if (!pt) continue;
        var side = String(pt.side || "").toUpperCase();
        if (side !== "BUY" && side !== "SELL") continue;
        var priceRaw = pt.price;
        if (priceRaw == null || priceRaw === "") continue;
        var price = Number(priceRaw);
        if (!isFinite(price) || price <= 0) continue;
        var at = null;
        if (mode === "minute") {
          at = toTsMinute(pt.date, pt.t);
          if (at == null) continue;
          if (o.minuteTsSet) { if (!o.minuteTsSet.has(at)) continue; }
          else if (String(pt.date || "") !== String(date8 || "")) continue;
        } else if (barIndexByTs) {
          var d8 = String(pt.date || "");
          if (d8.length !== 8) continue;
          at = toTs(d8);
          if (at == null || !barIndexByTs.has(at)) continue;
        }
        if (at == null) continue;
        var isBuy = (side === "BUY");
        var isPaper = (String(pt.mode || "") === "paper");
        out.markers.push({
          timestamp: at, price: price, text: (isBuy ? "B" : "S"),
          color: isBuy ? (pal.up || "#ff5b5b") : (pal.down || "#35c97f"),
          side: side, mode: isPaper ? "paper" : "live",
          qty: Number(pt.qty) || 0,
          amount: (pt.amount != null && isFinite(Number(pt.amount))) ? Number(pt.amount) : null,
          name: String(pt.name || ""), date: String(pt.date || ""), t: String(pt.t || ""), at: at
        });
      }
    }
    if (withCost) {
      if (cost.paper != null && isFinite(Number(cost.paper))) out.costLines.push({ price: Number(cost.paper), text: Number(cost.paper).toFixed(2), color: pal.line1 || "#ffd166" });
      if (cost.live != null && isFinite(Number(cost.live))) out.costLines.push({ price: Number(cost.live), text: Number(cost.live).toFixed(2), color: pal.line2 || "#4da3ff" });
    }
    return out;
  }
  // ---- 主力动向（2026-10-16）：payload.mf → 按日期索引（翻页/刷新均按日合并，字典持久）----
  var mfByDay = {}, mfCode = null, mfLookback = 20;
  function mergeMf(p) {
    if (!p || cur.period !== "d") return;
    var code = p.code || null;
    if (code && mfCode && code !== mfCode) mfByDay = {};   // 换票 → 清旧（防日期撞车）
    if (code) mfCode = code;
    var mf = (p.mf && typeof p.mf === "object") ? p.mf : null;
    if (!mf || !Array.isArray(p.bars)) return;
    if (mf.lookback != null) mfLookback = +mf.lookback;
    var A = function (a) { return Array.isArray(a) ? a : []; };
    var k1 = A(mf["主力资金"]), k2 = A(mf["主买"]), k3 = A(mf["占成交"]), k4 = A(mf["占流通"]), k5 = A(mf["q"]);
    for (var i = 0; i < p.bars.length; i++) {
      var d8 = String(p.bars[i].t).replace(/\D/g, "").slice(0, 8);
      if (d8.length !== 8) continue;
      var nul2 = function (x) { return (x == null || isNaN(+x)) ? null : +x; };
      var row = { mfMain: nul2(k1[i]), mfBuy: nul2(k2[i]), mfZc: nul2(k3[i]), mfZlt: nul2(k4[i]), mfQ: nul2(k5[i]) };
      mfByDay[d8] = (row.mfMain != null || row.mfZc != null || row.mfZlt != null) ? row : null;
    }
  }
  function payloadToChart(payload) {
    var p = (payload && typeof payload === "object") ? payload : {};
    var klineData = toKLineData(p.bars);
    return { klineData: klineData, stale: !!p.stale, asof: p.asof || null, code: p.code || null,
             hasIndicators: !!(p.indicators && typeof p.indicators === "object"),
             // 2026-10-19：服务端标记「该周期数据源不可用」（如板块周线 1w=5003）→ 图中央明确提示
             periodUnavailable: !!p.period_unavailable,
             unavailableReason: p.unavailable_reason || null };
  }
  function tsToDate8(ts) {
    var n = Number(ts);
    if (!isFinite(n)) return null;
    var dt = new Date(n);
    if (isNaN(dt.getTime())) return null;
    return "" + dt.getFullYear() + String(dt.getMonth() + 1).padStart(2, "0") + String(dt.getDate()).padStart(2, "0");
  }
  // 'YYYYMMDD' → 次日 'YYYYMMDD'（2026-10-12 分钟锚定用）：分钟档「窗口右端落在锚定日末根」，
  //   请求 before = 锚定日 + 1（后端口径：严格取 date < before 的末 limit 根）。
  function nextDate8(d8) {
    var s = String(d8 == null ? "" : d8).replace(/\D/g, "");
    if (s.length < 8) return null;
    var dt = new Date(+s.slice(0, 4), +s.slice(4, 6) - 1, +s.slice(6, 8));
    if (isNaN(dt.getTime())) return null;
    dt.setDate(dt.getDate() + 1);
    return "" + dt.getFullYear() + String(dt.getMonth() + 1).padStart(2, "0") + String(dt.getDate()).padStart(2, "0");
  }
  function hexToRgba(color, alpha) {
    if (!color) return "transparent";
    var s = String(color).trim();
    var r, g, b;
    var m6 = /^#([0-9a-f]{6})$/i.exec(s), m3 = /^#([0-9a-f]{3})$/i.exec(s);
    if (m6) { r = parseInt(m6[1].slice(0, 2), 16); g = parseInt(m6[1].slice(2, 4), 16); b = parseInt(m6[1].slice(4, 6), 16); }
    else if (m3) { r = parseInt(m3[1][0] + m3[1][0], 16); g = parseInt(m3[1][1] + m3[1][1], 16); b = parseInt(m3[1][2] + m3[1][2], 16); }
    else { var mr = /^rgba?\(([^)]+)\)$/i.exec(s); if (!mr) return s; var parts = mr[1].split(",").map(function (x) { return parseFloat(x); }); r = parts[0]; g = parts[1]; b = parts[2]; }
    var a = (alpha == null) ? 1 : alpha;
    return "rgba(" + r + "," + g + "," + b + "," + a + ")";
  }
  function lcTime(ms) {
    if (ms == null) return null;
    var d = new Date(ms);
    if (isNaN(d.getTime())) return null;
    // 2026-10-12 竞价秒级直铺：编码到**秒**（原分钟粒度会把同分钟秒级点编码成同一
    //   time → LC 重复时间戳报错 → 空白）。日线/分钟线 timestamp 秒位本为 0，不变；
    //   竞价秒级点（秒≠0）各自唯一。LC 约定 time 用 UTC 秒（本地墙钟重编码）不变。
    return Math.floor(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours(), d.getMinutes(), d.getSeconds()) / 1000);
  }

  // ================= 指标计算（前端自研，口径对齐投资科学/生产） =================
  var CA = 1e-4;
  function Dt(v, prev, n) { var a = 2 / (n + 1); return prev + a * (v - prev); }
  function Qt(v, prev, s, n) { return (prev == null) ? v : (n * v + (s - n) * prev) / s; }
  function Sn(bars, i, n) { if (i < n - 1) return null; var s = 0; for (var a = i - n + 1; a <= i; a++) s += (bars[a].amount == null ? 0 : bars[a].amount); return s / n; }
  function Mn(bars, i, n) { if (i < n - 1) return null; var lo = Infinity, hi = -Infinity; for (var a = i - n + 1; a <= i; a++) { var b = bars[a]; if (b.low < lo) lo = b.low; if (b.close > hi) hi = b.close; } return (bars[i].close - lo) / (hi - lo + CA) * 100; }
  function Si(bars, i, n) { if (i < n - 1) return null; var lo = Infinity, hi = -Infinity; for (var a = i - n + 1; a <= i; a++) { var b = bars[a]; if (b.low < lo) lo = b.low; if (b.high > hi) hi = b.high; } if (!isFinite(lo) || !isFinite(hi)) return null; return (bars[i].close - lo) / (hi - lo + CA) * 100; }
  function Mr(bars, i, n) { if (i < n - 1) return null; var s = 0; for (var a = i - n + 1; a <= i; a++) s += bars[a].close; return s / n; }
  function Ni(bars, i, v2, v4, v5) {
    var hi = -Infinity, lo = Infinity; var s = Math.max(0, i - 3);
    for (var x = s; x <= i; x++) { if (bars[x].high > hi) hi = bars[x].high; if (bars[x].low < lo) lo = bars[x].low; }
    var c = hi - lo;
    var u = c === 0 ? 0 : (hi - bars[i].close) / c * 100 - 90, m = Qt(u, v2, 4, 1), p = m + 100;
    var y = c === 0 ? 0 : (bars[i].close - lo) / c * 100, a4 = Qt(y, v4, 6, 1), f = Qt(a4, v5, 6, 1);
    var b = f + 100 - p;
    return { brick: Math.max(0, (b > 4 ? b : 0) - 4), var2: m, var4: a4, var5: f };
  }
  function Ri(bars, s, n, rsv, mf, ms, msig) {
    var L = bars.length;
    var o = { amountMA10: new Array(L).fill(null), amountMA20: new Array(L).fill(null), stochShort: new Array(L).fill(null), stochLong: new Array(L).fill(null), kdjK: new Array(L).fill(null), kdjD: new Array(L).fill(null), kdjJ: new Array(L).fill(null), macdDif: new Array(L).fill(null), macdDea: new Array(L).fill(null), macdHist: new Array(L).fill(null), trendShort: new Array(L).fill(null), trendLong: new Array(L).fill(null), brick: new Array(L).fill(null) };
    var e12 = new Array(L).fill(0), e26 = new Array(L).fill(0), te10 = new Array(L).fill(0), ts10 = new Array(L).fill(0);
    var v2 = null, v4 = null, v5 = null;
    for (var a = 0; a < L; a++) {
      o.amountMA10[a] = Sn(bars, a, 10); o.amountMA20[a] = Sn(bars, a, 20);
      o.stochShort[a] = Mn(bars, a, s); o.stochLong[a] = Mn(bars, a, n);
      var i = Si(bars, a, rsv);
      if (i != null) { var k = a > 0 ? o.kdjK[a - 1] : null, d = a > 0 ? o.kdjD[a - 1] : null; var K = ((k == null ? 50 : k) * 2 + i) / 3, D = ((d == null ? 50 : d) * 2 + K) / 3; o.kdjK[a] = K; o.kdjD[a] = D; o.kdjJ[a] = 3 * K - 2 * D; }
      var c = bars[a].close;
      var ema12 = a === 0 ? c : Dt(c, e12[a - 1], mf), ema26 = a === 0 ? c : Dt(c, e26[a - 1], ms); e12[a] = ema12; e26[a] = ema26;
      var m = ema12 - ema26; var dea = (a === 0 || o.macdDea[a - 1] == null) ? m : Dt(m, o.macdDea[a - 1], msig);
      o.macdDif[a] = m; o.macdDea[a] = dea; o.macdHist[a] = m - dea;
      var y = a === 0 ? c : Dt(c, te10[a - 1], 10), _ = a === 0 ? y : Dt(y, ts10[a - 1], 10); te10[a] = y; ts10[a] = _; o.trendShort[a] = _;
      var f = Mr(bars, a, 14), vv = Mr(bars, a, 28), bb = Mr(bars, a, 57), xx = Mr(bars, a, 114);
      o.trendLong[a] = (f != null && vv != null && bb != null && xx != null) ? (f + vv + bb + xx) / 4 : null;
      var g = Ni(bars, a, v2, v4, v5); o.brick[a] = g.brick; v2 = g.var2; v4 = g.var4; v5 = g.var5;
    }
    return o;
  }
  function Ti(bars, periods) {
    return periods.map(function (s) {
      var n = new Array(bars.length).fill(null);
      if (s < 1 || bars.length < 2) return n;
      var gain = null, loss = null;
      for (var i = 0; i < bars.length; i++) {
        if (i === 0) continue;
        var ch = bars[i].close - bars[i - 1].close, up = Math.max(ch, 0), ab = Math.abs(ch);
        gain = Qt(up, gain, s, 1); loss = Qt(ab, loss, s, 1);
        n[i] = i >= s ? (loss === 0 ? 100 : gain / loss * 100) : null;
      }
      return n;
    });
  }
  function calcInd(bars) { var k = DEFAULTS.sub.kdjP || {}, m = DEFAULTS.sub.macdP || {}; return Ri(bars, k.short || 3, k.long || 21, k.rsv || 9, m.fast || 12, m.slow || 26, m.signal || 9); }
  function rsiPeriods() { return DEFAULTS.sub.rsi.lines.map(function (l) { return l.period; }); }
  function smaVals(bars, n) {
    var out = new Array(bars.length).fill(null), sum = 0;
    for (var i = 0; i < bars.length; i++) { sum += bars[i].close; if (i >= n) sum -= bars[i - n].close; if (i >= n - 1) out[i] = sum / n; }
    return out;
  }
  function bollCalc(bars, n, k) {
    var mid = smaVals(bars, n), up = new Array(bars.length).fill(null), dn = new Array(bars.length).fill(null);
    for (var i = 0; i < bars.length; i++) {
      if (mid[i] == null) continue;
      var s = 0; for (var j = i - n + 1; j <= i; j++) s += Math.pow(bars[j].close - mid[i], 2);
      var sd = Math.sqrt(s / n); up[i] = mid[i] + k * sd; dn[i] = mid[i] - k * sd;
    }
    return { mid: mid, up: up, dn: dn };
  }

  // ================= 超级趋势（2026-10-26）=================
  // 算法正本：thl_re/thl_clone/indicators.js L198 supertrend()。**算法一行未改**，仅去掉模块包装。
  //   src：0=hl2 / 1=close / 2=ohlc4；atrAlgo：0=SMA / 1=RMA（默认 RMA）；返回 {lower, upper, dir}，dir 1=多 -1=空。
  function stTrueRange(high, low, close) {
    var n = Math.min(high.length, low.length, close.length), out = new Array(n);
    for (var i = 0; i < n; i++) {
      var h = high[i], l = low[i];
      if (i === 0) out[i] = h - l;
      else { var pc = close[i - 1]; out[i] = Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)); }
    }
    return out;
  }
  function supertrendCalc(o, h, l, c, period, mult, src, atrAlgo) {
    period = period || 10;
    mult = mult === undefined ? 3 : mult;
    src = src === undefined ? 0 : src;
    atrAlgo = atrAlgo === undefined ? 1 : atrAlgo;
    var n = c.length, tr = stTrueRange(h, l, c), a = new Array(n).fill(null);
    var i, j;
    if (atrAlgo === 0) {
      for (i = period - 1; i < n; i++) { var s = 0; for (j = i - period + 1; j <= i; j++) s += tr[j]; a[i] = s / period; }
    } else if (n >= period) {
      var prev = 0;
      for (i = 0; i < period; i++) prev += tr[i];
      prev /= period; a[period - 1] = prev;
      for (i = period; i < n; i++) { prev = (prev * (period - 1) + tr[i]) / period; a[i] = prev; }
    }
    var lower = new Array(n).fill(null), upper = new Array(n).fill(null), dir = new Array(n).fill(1);
    var d = 1, pl = null, pu = null;
    for (i = 0; i < n; i++) {
      var basis = src === 0 ? (h[i] + l[i]) * 0.5 : src === 1 ? c[i] : (h[i] + o[i] + l[i] + c[i]) * 0.25;
      var av = a[i];
      if (av === null) { dir[i] = d; continue; }
      var ru = basis + av * mult, rl = basis - av * mult, fl, fu;
      if (pl === null) { fl = rl; fu = ru; }
      else {
        var pc = c[i - 1];
        fu = pc <= pu ? Math.min(ru, pu) : ru;
        fl = pc >= pl ? Math.max(rl, pl) : rl;
      }
      if (d === 1 && c[i] < fl) d = -1;
      else if (d === -1 && c[i] > fu) d = 1;
      pl = fl; pu = fu; lower[i] = fl; upper[i] = fu; dir[i] = d;
    }
    return { lower: lower, upper: upper, dir: dir };
  }
  // kd（LC 格式 {timestamp,open,high,low,close}）→ 超级趋势各线
  //   形态口径（2026-10-26 主人提供**原版实拍截图**后定稿）：
  //     原版 = **一条连续阶梯线**，翻转处竖直跳一下并换色；同一时间段只有一条线。
  //     配色：上涨段=绿在价格**下方**（支撑）；下跌段=红在价格**上方**（压力）。
  //     ⚠ 规格文档写的「红=支撑(涨)/绿=压力(跌)」与原版实拍相反 —— 以截图为准。
  //   实现：多头点进 upLine、空头点进 dnLine，另一侧填 null 自然断线；
  //         并在**翻转点给即将结束的那条也补一个点**（取新段带值），两条在翻转点相遇 → 视觉一条线。
  function supertrendKd(kd, cfg) {
    var c = cfg || {}, n = kd.length, o = [], h = [], l = [], cl = [];
    for (var i = 0; i < n; i++) { o.push(kd[i].open); h.push(kd[i].high); l.push(kd[i].low); cl.push(kd[i].close); }
    var r = supertrendCalc(o, h, l, cl, c.period || 10, c.mult === undefined ? 3 : c.mult,
      c.src === undefined ? 0 : c.src, c.atrAlgo === undefined ? 1 : c.atrAlgo);
    var up = new Array(n).fill(null), dn = new Array(n).fill(null), dots = [], flips = [];
    for (var k = 0; k < n; k++) {
      // 2026-10-28 主人：翻转处**不强行连接**（截图：红绿交接允许断开）。
      //   各段只写自己方向上的点，翻转点另一侧置 null（setDataLine 写空点断线）。
      if (r.dir[k] === 1) {
        up[k] = r.lower[k];
      } else {
        dn[k] = r.upper[k];
      }
      if (k > 0 && r.dir[k] !== r.dir[k - 1]) {
        flips.push(k);
        var dp = r.dir[k] === 1 ? r.lower[k] : r.upper[k];
        dots.push({ i: k, dir: r.dir[k], price: dp });
      }
    }
    return { lower: r.lower, upper: r.upper, dir: r.dir, upLine: up, dnLine: dn, dots: dots, flips: flips };
  }

  // 2026-10-28 主人：同一时间只能有一条线，翻转处允许断开。
  //   不依赖 LC 的 whitespace 断线（实测空点仍会把前后连成一条长线，视觉就是两条并行），
  //   改为**按方向分段、每段一个 series**：段与段是不同 series，物理上不可能连成一条。
  function supertrendSegs(stv) {
    var segs = [], start = -1, cur = null;
    for (var i = 0; i < stv.dir.length; i++) {
      var d = stv.dir[i], v = d === 1 ? stv.lower[i] : stv.upper[i];
      if (v == null) {
        if (start >= 0) { segs.push({ dir: cur, from: start, to: i - 1 }); start = -1; cur = null; }
        continue;
      }
      if (start < 0) { start = i; cur = d; }
      else if (d !== cur) { segs.push({ dir: cur, from: start, to: i - 1 }); start = i; cur = d; }
    }
    if (start >= 0) segs.push({ dir: cur, from: start, to: stv.dir.length - 1 });
    return segs;
  }
  /** → [{color, arr}]：每段一条 series，arr 只在本段有值。 */
  function supertrendSeriesList(stv, kd, cRise, cFall, alpha) {
    var out = [], segs = supertrendSegs(stv);
    // 2026-11-08 主人标注 88：超级趋势增加透明度调节。alpha 缺省=1（完全不透明，与旧行为一致）。
    var a = (alpha == null) ? 1 : Math.max(0.05, Math.min(1, +alpha || 1));
    for (var k = 0; k < segs.length; k++) {
      var sg = segs[k], arr = new Array(kd.length).fill(null);
      for (var i = sg.from; i <= sg.to; i++) arr[i] = sg.dir === 1 ? stv.lower[i] : stv.upper[i];
      var col = sg.dir === 1 ? cRise : cFall;
      if (a < 1) { try { col = hexToRgba(col, a); } catch (e) {} }
      out.push({ color: col, arr: arr });
    }
    return out;
  }

  // ================= 缠论（2026-10-26）=================
  // 算法正本：thl_re/thl_clone/chanlun.js（包含合并 L96 / 分型 L145 / 笔 L195 / 线段 L503 / 中枢 L591）。
  //   **算法一行未改**；只搬 compute() 需要的因果链：合并K → 分型 → 笔 → 线段 → 笔中枢/线段中枢。
  //   调用约定同正本：入参必须是**数组**，每项 {t,o,h,l,c,v}（传 {o:[],h:[]} 对象会返回空）。
  var CHAN_INF = Infinity;
  function chanIsMerged(arr) { return !!(arr && arr.length && arr[0] && arr[0].mk === 1); }
  function chanToBars(x) {
    if (!x) return [];
    if (Array.isArray(x)) return x;
    if (Array.isArray(x.o) && typeof x.n === 'number') {
      var out = new Array(x.n);
      for (var i = 0; i < x.n; i++) out[i] = { t: '', o: +x.o[i], h: +x.h[i], l: +x.l[i], c: +x.c[i], v: +(x.v ? x.v[i] : 0) };
      return out;
    }
    return [];
  }
  function chanPenHigh(p) { return Math.max(p.startPrice, p.endPrice); }
  function chanPenLow(p) { return Math.min(p.startPrice, p.endPrice); }
  function chanMergeBars(bars) {
    bars = chanToBars(bars);
    var out = [];
    for (var k = 0; k < bars.length; k++) {
      var b = bars[k], h = +b.h, l = +b.l;
      if (!isFinite(h) || !isFinite(l)) continue;
      if (!out.length) { out.push({ mk: 1, i: k, e: k, mh: h, ml: l, hiIdx: k, loIdx: k, dir: 0, cnt: 1 }); continue; }
      var last = out[out.length - 1];
      var contained = (last.mh >= h && last.ml <= l) || (last.mh <= h && last.ml >= l);
      if (!contained) { out.push({ mk: 1, i: k, e: k, mh: h, ml: l, hiIdx: k, loIdx: k, dir: 0, cnt: 1 }); continue; }
      var up;
      if (out.length >= 2) up = last.mh > out[out.length - 2].mh; else up = +b.c >= +b.o;
      if (up) {
        if (h > last.mh) { last.mh = h; last.hiIdx = k; }
        if (l > last.ml) { last.ml = l; last.loIdx = k; }
        last.dir = 1;
      } else {
        if (h < last.mh) { last.mh = h; last.hiIdx = k; }
        if (l < last.ml) { last.ml = l; last.loIdx = k; }
        last.dir = -1;
      }
      last.e = k; last.cnt += 1;
    }
    return out;
  }
  function chanFindFractals(mergedOrBars) {
    var merged = chanIsMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars);
    var out = [];
    for (var i = 1; i + 1 < merged.length; i++) {
      var a = merged[i - 1], b = merged[i], c = merged[i + 1];
      var kind = null, price = 0, lo = 0, hi = 0, priceIdx = 0;
      if (b.mh > a.mh && b.mh > c.mh) { kind = 'top'; price = b.mh; priceIdx = b.hiIdx; lo = Math.max(a.ml, c.ml); hi = b.mh; }
      else if (b.ml < a.ml && b.ml < c.ml) { kind = 'bottom'; price = b.ml; priceIdx = b.loIdx; lo = b.ml; hi = Math.min(a.mh, c.mh); }
      else continue;
      var nx = merged[i + 2];
      out.push({ kind: kind, mi: i, priceIdx: priceIdx, price: price, timeIdx: c.i, zoneLo: lo, zoneHi: hi,
        confirmIdx: nx ? nx.i : CHAN_INF, confirmed: !!nx });
    }
    return out;
  }
  function chanBuildPens(mergedOrBars, opts) {
    opts = opts || {};
    var breakMode = !!opts.brk;
    var merged = chanIsMerged(mergedOrBars) ? mergedOrBars : chanMergeBars(mergedOrBars);
    var fracs = opts.fractals || chanFindFractals(merged);
    var minGap = opts.minGap === undefined ? 2 : opts.minGap;
    var seq = [];
    for (var fi = 0; fi < fracs.length; fi++) {
      var f = fracs[fi];
      if (!seq.length) { f.pushConfirm = f.confirmIdx; seq.push(f); continue; }
      var last = seq[seq.length - 1];
      if (f.kind === last.kind) {
        var better = f.kind === 'top' ? f.price > last.price : f.price < last.price;
        if (better) { var pcf = last.pushConfirm; f.pushConfirm = pcf; seq[seq.length - 1] = f; }
        continue;
      }
      var priceOk = f.kind === 'top' ? f.price > last.price : f.price < last.price;
      var gapOk = (f.mi - last.mi) >= minGap;
      var brk = false;
      if (!priceOk) continue;
      if (!gapOk && breakMode && seq.length >= 2) {
        var anchor = seq[seq.length - 2];
        brk = f.kind === 'top' ? f.price > anchor.price : f.price < anchor.price;
      }
      if (gapOk || brk) { f.pushConfirm = f.confirmIdx; seq.push(f); }
    }
    var pens = [];
    for (var k = 0; k + 1 < seq.length; k++) {
      var s = seq[k], e = seq[k + 1];
      var third = k + 2 < seq.length ? seq[k + 2] : null;
      var eConf = third ? third.pushConfirm : CHAN_INF;
      pens.push({ dir: s.kind === 'bottom' ? 1 : -1, startIdx: s.priceIdx, startPrice: s.price, endIdx: e.priceIdx, endPrice: e.price,
        high: Math.max(s.price, e.price), low: Math.min(s.price, e.price), startMi: s.mi, endMi: e.mi,
        startConfirm: e.pushConfirm, endConfirm: eConf, confirmIdx: eConf, confirmed: !!third && eConf !== CHAN_INF });
    }
    if (breakMode && seq.length >= 2 && merged.length) {
      var tail = merged[merged.length - 1], lastPen = pens[pens.length - 1], anchor2 = seq[seq.length - 2];
      if (lastPen && tail) {
        if (lastPen.dir === 1 && tail.ml < anchor2.price) {
          pens.push({ dir: -1, startIdx: seq[seq.length - 1].priceIdx, startPrice: seq[seq.length - 1].price, endIdx: tail.e, endPrice: tail.ml,
            high: seq[seq.length - 1].price, low: tail.ml, startMi: seq[seq.length - 1].mi, endMi: merged.length - 1,
            startConfirm: seq[seq.length - 1].confirmIdx, endConfirm: CHAN_INF, confirmIdx: CHAN_INF, confirmed: false });
        } else if (lastPen.dir === -1 && tail.mh > anchor2.price) {
          pens.push({ dir: 1, startIdx: seq[seq.length - 1].priceIdx, startPrice: seq[seq.length - 1].price, endIdx: tail.e, endPrice: tail.mh,
            high: tail.mh, low: seq[seq.length - 1].price, startMi: seq[seq.length - 1].mi, endMi: merged.length - 1,
            startConfirm: seq[seq.length - 1].confirmIdx, endConfirm: CHAN_INF, confirmIdx: CHAN_INF, confirmed: false });
        }
      }
    }
    return pens;
  }
  function chanMergeFeature(elems) {
    var out = [];
    for (var k = 0; k < elems.length; k++) {
      var e = elems[k];
      if (!out.length) { out.push({ hi: e.hi, lo: e.lo, pi: e.pi, pe: e.pe, pEnd: e.pEnd, pushConfirm: e.pEnd }); continue; }
      var last = out[out.length - 1];
      var cont = (last.hi >= e.hi && last.lo <= e.lo) || (last.hi <= e.hi && last.lo >= e.lo);
      if (!cont) { out.push({ hi: e.hi, lo: e.lo, pi: e.pi, pe: e.pe, pEnd: e.pEnd, pushConfirm: e.pEnd }); continue; }
      var up = k >= 2 ? (elems[k - 1].hi > elems[k - 2].hi) : (e.hi > last.hi);
      if (up) { last.hi = Math.max(last.hi, e.hi); last.lo = Math.max(last.lo, e.lo); }
      else { last.hi = Math.min(last.hi, e.hi); last.lo = Math.min(last.lo, e.lo); }
      last.pe = e.pe; last.pEnd = e.pEnd;
    }
    return out;
  }
  function chanCollectFeature(pens, from, d) {
    var out = [];
    for (var k = from; k < pens.length; k += 2) {
      if (pens[k].dir !== d) break;
      if (!(pens[k].endConfirm < CHAN_INF)) break;
      out.push({ hi: chanPenHigh(pens[k]), lo: chanPenLow(pens[k]), pi: k, pe: k, pEnd: pens[k].endConfirm });
    }
    return out;
  }
  function chanReverseFractal(pens, peakElem, dir) {
    var raw = chanCollectFeature(pens, peakElem.pi + 1, dir);
    if (raw.length < 3) return { ok: false, pEnd: CHAN_INF };
    var mm = chanMergeFeature(raw);
    for (var j = 1; j + 1 < mm.length; j++) {
      var a = mm[j - 1], b = mm[j], c = mm[j + 1];
      var isF = dir === 1 ? (b.hi > a.hi && b.hi > c.hi) : (b.lo < a.lo && b.lo < c.lo);
      if (!isF) continue;
      if (!(c.pushConfirm < CHAN_INF)) return { ok: false, pEnd: CHAN_INF };
      return { ok: true, pEnd: c.pushConfirm };
    }
    return { ok: false, pEnd: CHAN_INF };
  }
  function chanNextFractalConfirm(m, fromIdx, wantTop) {
    for (var j = fromIdx + 1; j + 1 < m.length; j++) {
      var a = m[j - 1], b = m[j], c = m[j + 1];
      var isF = wantTop ? (b.hi > a.hi && b.hi > c.hi) : (b.lo < a.lo && b.lo < c.lo);
      if (!isF) continue;
      if (!(c.pushConfirm < CHAN_INF)) return null;
      return c.pushConfirm;
    }
    return null;
  }
  function chanGroupEndPen(pens, elem) { return elem.pi - 1; }
  function chanFractalEnd(pens, start, dir, mode) {
    var wantTop = dir === 1;
    var raw = chanCollectFeature(pens, start + 1, -dir);
    if (raw.length < 3) return null;
    var m = chanMergeFeature(raw);
    for (var fi = 0; fi + 1 < m.length; fi++) {
      var b = m[fi], c = m[fi + 1];
      if (!(c.pushConfirm < CHAN_INF)) continue;
      var a = fi > 0 ? m[fi - 1] : null;
      if (!a && b.pi === b.pe) continue;
      var isF = wantTop ? (b.hi > c.hi && (!a || b.hi > a.hi)) : (b.lo < c.lo && (!a || b.lo < a.lo));
      if (!isF) continue;
      var endPen = chanGroupEndPen(pens, b);
      if (endPen < start + 2) continue;
      var conf = c.pushConfirm;
      if (mode <= 1) {
        var gap = a ? (wantTop ? (b.lo > a.hi) : (b.hi < a.lo)) : false;
        if (gap) {
          var nc = chanNextFractalConfirm(m, fi, wantTop);
          if (nc === null) continue;
          if (nc > conf) conf = nc;
        } else {
          var rf = chanReverseFractal(pens, b, dir);
          if (!rf.ok) continue;
          if (rf.pEnd > conf) conf = rf.pEnd;
        }
      }
      return { endPen: endPen, conf: conf };
    }
    return null;
  }
  function chanMakeSeg(dir, startPen, endPen, sp, ep, pens, conf) {
    var hi = -CHAN_INF, lo = CHAN_INF;
    for (var k = startPen; k <= endPen; k++) {
      if (pens[k].high > hi) hi = pens[k].high;
      if (pens[k].low < lo) lo = pens[k].low;
    }
    return { dir: dir, startPen: startPen, endPen: endPen, startIdx: sp.startIdx, startPrice: sp.startPrice,
      endIdx: ep.endIdx, endPrice: ep.endPrice, high: hi, low: lo, confirmIdx: conf, confirmed: conf !== CHAN_INF,
      pens: pens.slice(startPen, endPen + 1) };
  }
  function chanBuildSegments(pens, opts) {
    opts = opts || {};
    var mode = opts.version === undefined ? 2 : (+opts.version | 0);
    var segs = [];
    if (!pens || pens.length < 3) return segs;
    var start = 0, dir = pens[0].dir, guard = 0;
    while (start + 2 < pens.length && guard++ < 5000) {
      var built = chanFractalEnd(pens, start, dir, mode);
      if (!built && mode === 3) {
        for (var q = start + 3; q < pens.length; q++) {
          if (!(pens[q].endConfirm < CHAN_INF)) break;
          if (pens[q].dir === dir) continue;
          if (dir === 1 ? pens[q].endPrice < pens[start].startPrice - 1e-12 : pens[q].endPrice > pens[start].startPrice + 1e-12) {
            built = { endPen: q - 1, conf: pens[q].confirmIdx };
            break;
          }
        }
      }
      if (!built) break;
      var c2 = built.conf;
      if (segs.length && c2 < segs[segs.length - 1].confirmIdx) c2 = segs[segs.length - 1].confirmIdx;
      if (c2 < pens[start].startConfirm) c2 = pens[start].startConfirm;
      segs.push(chanMakeSeg(dir, start, built.endPen, pens[start], pens[built.endPen], pens, c2));
      start = built.endPen + 1;
      dir = -dir;
    }
    var lastConf = segs.length ? segs[segs.length - 1].endPen + 1 : 0;
    if (pens.length > lastConf + 2) {
      var d0 = pens[lastConf].dir, tail = pens.length - 1;
      while (tail > lastConf && pens[tail].dir !== d0) tail -= 1;
      if (tail >= lastConf + 2) {
        var ts = chanMakeSeg(d0, lastConf, tail, pens[lastConf], pens[tail], pens, CHAN_INF);
        ts.tentative = true;
        segs.push(ts);
      }
    }
    return segs;
  }
  function chanBuildPivots(units, opts) {
    opts = opts || {};
    var level = opts.level || 'seg';
    var version = opts.version === undefined ? 0 : (+opts.version | 0);
    var maxUnits = opts.maxUnits === undefined ? 9 : opts.maxUnits;
    var out = [];
    if (!units || units.length < 3) return out;
    var i = 0;
    while (i + 2 < units.length) {
      var zg = Math.min(units[i].high, units[i + 1].high, units[i + 2].high);
      var zd = Math.max(units[i].low, units[i + 1].low, units[i + 2].low);
      if (!(zg > zd)) { i += 1; continue; }
      var j = i + 2;
      while (j + 1 < units.length) {
        var u = units[j + 1];
        var overlaps = u.low < zg && u.high > zd;
        if (!overlaps) break;
        if (version === 1 && (j + 1 - i + 1) >= maxUnits) break;
        j += 1;
      }
      out.push({ level: level, zg: zg, zd: zd, startUnit: i, endUnit: j,
        startIdx: units[i].startIdx, endIdx: units[j].endIdx,
        confirmIdx: units[i + 2].confirmIdx,
        endConfirmIdx: (j + 1 < units.length) ? units[j + 1].confirmIdx : CHAN_INF,
        open: j >= units.length - 1, is3rdEnd: (j + 1 < units.length) });
      i = j + 1;
    }
    for (var q = 0; q < out.length; q++) out[q].index = q;
    return out;
  }
  // 趋势（正本 classifyTrend 逐字搬，2026-11-13）：比最新两个中枢 → 后一个整体在上=上涨、在下=下跌、重叠或只有一个=盘整
  function chanClassifyTrend(pivots) {
    if (!pivots || pivots.length < 2) return 'flat';
    var a = pivots[pivots.length - 2], b = pivots[pivots.length - 1];
    if (b.zd > a.zg) return 'up';
    if (b.zg < a.zd) return 'down';
    return 'flat';
  }
  // 三类买卖点（正本 findBSP 逐字搬，2026-11-13）：只认线段/笔与中枢的几何关系，不看背驰。
  //   B1 = 趋势中新极值（左侧信号，无右侧）；B2 = 一买后前一个不破低的回抽；B3 = 中枢后不回中枢的回抽（严格 >）
  //   过期规则：只认最新一段 → res.current（segIdx === 最后一段）；events 为全部历史（档位用）
  function chanFindBSP(segments, pivots) {
    var res = { events: [], current: [], trend: 'flat' };
    if (!segments || !segments.length) return res;
    pivots = pivots || [];
    function pivotsBefore(k) {
      var out = [];
      for (var i = 0; i < pivots.length; i++) {
        if (pivots[i].endUnit < k) out.push(pivots[i]); else break;
      }
      return out;
    }
    function extremeBefore(k, isLow) {
      var v = isLow ? CHAN_INF : -CHAN_INF;
      for (var i = 0; i < k; i++) {
        var x = isLow ? segments[i].low : segments[i].high;
        if (isLow ? x < v : x > v) v = x;
      }
      return v;
    }
    var b1 = null, s1 = null;
    var b3Used = {}, s3Used = {};
    for (var k = 0; k < segments.length; k++) {
      var seg = segments[k];
      var ps = pivotsBefore(k);
      var p = ps.length ? ps[ps.length - 1] : null;
      var trend = chanClassifyTrend(ps);
      var isBuy = seg.dir === -1;
      var segConf = seg.confirmIdx;
      var emit = function (kind, price, left) {
        res.events.push({ kind: kind, segIdx: k, idx: seg.endIdx, price: price, side: isBuy ? 'buy' : 'sell',
          level: 'seg', pivotIdx: p ? p.index : -1, left: left,
          right: !left && segConf !== CHAN_INF && segConf !== null && segConf !== undefined, confirmIdx: segConf });
      };
      var madeNew = false;
      if (trend === (isBuy ? 'down' : 'up')) {
        var ref = extremeBefore(p ? p.startUnit : k, isBuy);
        madeNew = isBuy ? (seg.low < ref) : (seg.high > ref);
      }
      if (madeNew) {
        if (isBuy) { b1 = { k: k, low: seg.low }; emit('B1', seg.low, true); }
        else { s1 = { k: k, high: seg.high }; emit('S1', seg.high, true); }
      } else if (isBuy && b1) {
        if (seg.low > b1.low) { emit('B2', seg.low, false); b1 = null; }
        else { b1 = { k: k, low: seg.low }; emit('B1', seg.low, true); }
      } else if (!isBuy && s1) {
        if (seg.high < s1.high) { emit('S2', seg.high, false); s1 = null; }
        else { s1 = { k: k, high: seg.high }; emit('S1', seg.high, true); }
      }
      if (p) {
        if (isBuy && !b3Used[p.index] && seg.low > p.zg) { b3Used[p.index] = 1; emit('B3', seg.low, false); }
        else if (!isBuy && !s3Used[p.index] && seg.high < p.zd) { s3Used[p.index] = 1; emit('S3', seg.high, false); }
      }
    }
    res.trend = chanClassifyTrend(pivots);
    var lastK = segments.length - 1;
    res.current = res.events.filter(function (e) { return e.segIdx === lastK; });
    return res;
  }
  // 一次算全（对应正本 compute()，只保留渲染需要的结构）
  function chanlunCompute(barsLike, params) {
    var bars = chanToBars(barsLike);
    var p = { pen_version: 0, seg_version: 2, box_version: 0 };
    if (params) for (var k in params) if (params.hasOwnProperty(k)) p[k] = params[k];
    var merged = chanMergeBars(bars);
    var fractals = chanFindFractals(merged);
    var pens = chanBuildPens(merged, { fractals: fractals, brk: +p.pen_version === 1 });
    var segments = chanBuildSegments(pens, { version: +p.seg_version });
    var pivots = chanBuildPivots(segments, { level: 'seg', version: +p.box_version });
    var penPivots = chanBuildPivots(pens, { level: 'pen', version: +p.box_version });
    // 2026-11-13 夏天：线段级 + 笔级各算一套买卖点（与正本 compute 同口径）
    var bsp = chanFindBSP(segments, pivots);
    var penBsp = chanFindBSP(pens, penPivots);
    return { bars: bars, merged: merged, fractals: fractals, pens: pens, segments: segments, pivots: pivots, penPivots: penPivots,
      bsp: bsp, penBsp: penBsp, trend: chanClassifyTrend(pivots), params: p };
  }
  // kd（LC 格式）→ 笔线 / 线段线 / 中枢框 / 合并K / 分型 / 买卖点 / 趋势
  function chanlunKd(kd, cfg) {
    var c = cfg || {}, n = kd.length, barsLike = [];
    for (var i = 0; i < n; i++) {
      var k = kd[i];
      barsLike.push({ t: String(k.t8 || k.timestamp), o: k.open, h: k.high, l: k.low, c: k.close, v: k.volume == null ? 0 : k.volume });
    }
    // 算法参数（2026-11-13 夏天：三项开放下拉；缺省照正本 DEFAULTS —— 严笔 / 特征分型 / 经典中枢）
    var segV = (c.segAlgo == null) ? 2 : (+c.segAlgo | 0);
    if (segV < 0 || segV > 3) segV = 2;
    var algo = { pen_version: ((+c.penAlgo | 0) === 1 ? 1 : 0), seg_version: segV, box_version: ((+c.boxAlgo | 0) === 1 ? 1 : 0) };
    var st = chanlunCompute(barsLike, algo);
    var penLine = new Array(n).fill(null), segLine = new Array(n).fill(null);
    st.pens.forEach(function (p2) {
      if (p2.startIdx >= 0 && p2.startIdx < n) penLine[p2.startIdx] = p2.startPrice;
      if (p2.endIdx >= 0 && p2.endIdx < n) penLine[p2.endIdx] = p2.endPrice;
    });
    st.segments.forEach(function (s2) {
      if (s2.startIdx >= 0 && s2.startIdx < n) segLine[s2.startIdx] = s2.startPrice;
      if (s2.endIdx >= 0 && s2.endIdx < n) segLine[s2.endIdx] = s2.endPrice;
    });
    var boxes = [];
    if (c.boxPen !== false) st.penPivots.forEach(function (p3) { boxes.push({ s: p3.startIdx, e: p3.endIdx, zg: p3.zg, zd: p3.zd, kind: 'pen' }); });
    if (c.boxSeg !== false) st.pivots.forEach(function (p3) { boxes.push({ s: p3.startIdx, e: p3.endIdx, zg: p3.zg, zd: p3.zd, kind: 'seg' }); });
    // 笔价值区（2026-11-13 夏天）：只读已确认笔，日线根，统计档沿用 _vpReadStat（跨度/40），不拉分钟。
    var bands = [];
    if (c.penValue) {
      var pn = Math.max(2, Math.min(10, +c.penValueN || 3));
      // 未确认笔也画（2026-11-13 夏天）：只看 confirmed 会永远慢一拍；样式区分，不另算口径。
      var allPens = st.pens.filter(function (p4) { return p4 && p4.startIdx != null && p4.endIdx != null; });
      allPens.slice(-pn).forEach(function (p4) {
        var s4 = Math.max(0, Math.min(n - 1, +p4.startIdx)), e4 = Math.max(0, Math.min(n - 1, +p4.endIdx));
        if (!(e4 > s4)) return;
        var pb = [], blo = Infinity, bhi = -Infinity;
        for (var q4 = s4; q4 <= e4; q4++) {
          var k4 = kd[q4]; if (!k4) continue;
          var lo4 = +k4.low, hi4 = +k4.high, v4 = +k4.volume || 0;
          if (!(hi4 >= lo4) || !(v4 > 0)) continue;
          pb.push({ low: lo4, high: hi4, volume: v4 });
          if (lo4 < blo) blo = lo4;
          if (hi4 > bhi) bhi = hi4;
        }
        if (!pb.length || !(bhi > blo)) return;
        var rd4 = _vpReadStat(pb, blo, bhi, 70, 0.01);
        if (!rd4) return;
        bands.push({ s: s4, e: e4, dir: +p4.dir || 1, confirmed: p4.confirmed === true, vah: rd4.vah, poc: rd4.poc, val: rd4.val });
      });
    }
    // 合并K 矩形（正本 draw 第 1 段）：只画真正合并过的（cnt>=2）；宽度由 mergeWidth 控制
    var merges = [];
    if (c.showMerge) {
      st.merged.forEach(function (m) { if (m.cnt >= 2) merges.push({ s: m.i, e: m.e, dir: m.dir, hi: m.mh, lo: m.ml }); });
    }
    // 分型三角（正本 draw 第 2 段）：未确认的保留在列表里，由绘制侧降透明度
    var fractals = [];
    if (c.showFractal) {
      st.fractals.forEach(function (f) { fractals.push({ i: f.timeIdx, price: f.price, kind: f.kind, confirmed: f.confirmed === true }); });
    }
    // 买卖点（正本 findBSP）：档位 last = 只认最新一段（正本 current）、all = 全部历史（正本 events）
    //   标注位置 bspAnchor（2026-11-13 晚，主人要）：extreme = 标在极值日（正本口径，事后回标）；
    //   confirm = 改标在「该结构可确认」的那根（正本各结构都带 confirmIdx），价格取确认日收盘。
    var bspPick = function (r) { return (!r) ? [] : (String(c.bspRange || "last") === "all" ? r.events : r.current); };
    var bspAnchor = (String(c.bspAnchor || "extreme") === "confirm") ? "confirm" : "extreme";
    var bspOut = function (list) {
      return list.map(function (e) {
        var conf = (e.confirmIdx === CHAN_INF || e.confirmIdx == null) ? null : (e.confirmIdx | 0);
        var bi = e.idx, bprice = e.price, pending = (conf == null);
        if (bspAnchor === "confirm" && conf != null && conf >= 0 && conf < n) {
          var cb = kd[conf];
          bi = conf;
          if (cb && cb.close != null && isFinite(+cb.close)) bprice = +cb.close;
          pending = false;
        }
        return { i: bi, price: bprice, kind: e.kind, side: e.side, left: !!e.left,
          confirmed: !pending, pending: pending, anchor: bspAnchor, confirmIdx: conf };
      });
    };
    var bspSeg = c.showSegBSP ? bspOut(bspPick(st.bsp)) : [];
    var bspPen = c.showPenBSP ? bspOut(bspPick(st.penBsp)) : [];
    return { st: st, penLine: penLine, segLine: segLine, boxes: boxes, bands: bands,
      merges: merges, fractals: fractals, bspSeg: bspSeg, bspPen: bspPen,
      trend: st.trend, algo: algo,
      counts: { merged: st.merged.length, fractals: st.fractals.length, pens: st.pens.length, segs: st.segments.length, penPivots: st.penPivots.length, segPivots: st.pivots.length,
        merges: merges.length, bspSeg: bspSeg.length, bspPen: bspPen.length } };
  }

  // ================= 默认设置（沿用 tckx 默认；tools 为弹窗新增） =================
  var MAIN_DEFAULT = {
    defaultTrend: { enabled: true, lines: [{ label: "短线", period: 20, color: "#7C4DFF", visible: true }, { label: "长线", period: 60, color: "#F9A825", visible: true }] },
    ma: { enabled: false, lines: [{ label: "MA5", period: 5, color: "#2196F3", width: 1, visible: true }, { label: "MA10", period: 10, color: "#E91E63", width: 1, visible: true }, { label: "MA20", period: 20, color: "#FF9800", width: 1, visible: true }] },
    ma2: { enabled: false, lines: [{ label: "MA30", period: 30, color: "#8B5CF6", width: 1, visible: true }, { label: "MA60", period: 60, color: "#10B981", width: 1, visible: true }, { label: "MA120", period: 120, color: "#64748B", width: 1, visible: true }] },
    boll: { enabled: false, period: 20, multiplier: 2, colors: { upper: "#26A69A", middle: "#607D8B", lower: "#26A69A" }, widths: { upper: 1, middle: 1, lower: 1 } },
    // 2026-10-26 超级趋势：默认全关（不改变现有首屏）；参数照原版默认（ATR 10 / 倍数 3 / hl2 / RMA）。
    //   颜色不存配置：多头段取主题 pal.up、空头段取 pal.down（涨跌色只认主题，不散落硬编码）。
    supertrend: { enabled: false, period: 10, mult: 3, src: 0, atrAlgo: 1, alpha: 1 },
    // 2026-10-26 缠论：默认全关；四个开关默认全开（参数照正本 DEFAULTS: seg_version=2 特征分型）。
    // 2026-11-13 夏天：与正本补齐同级 —— 新增项**全部默认关**（不改首屏与现有 5 个开关行为）：
    //   合并K / 分型 / 线段买卖点 / 笔买卖点 / 趋势读数默认 false；三项算法参数默认值 = 正本 DEFAULTS（严笔/特征分型/经典）。
    //   bspAnchor（当晚补）：买卖点标注位置 —— extreme 标在极值日（原有行为）、confirm 标在可确认日。
    chanlun: { enabled: false, boxPen: true, boxSeg: true, showPens: true, showSegs: true, penValue: false, penValueN: 3,
      showMerge: false, mergeWidth: 14, showFractal: false,
      showSegBSP: false, showPenBSP: false, bspRange: "last", bspAnchor: "extreme", showTrend: false,
      penAlgo: 0, segAlgo: 2, boxAlgo: 0 },
    mainOrder: ["defaultTrend", "ma", "ma2", "boll", "supertrend", "chanlun"]   // 2026-10-16：主图面板拖动排序（持久化）
  };
  var SUB_DEFAULT = {
    amount: true, amv: true, kdj: true, brick: true, macd: true, mf: true,
    mfLookback: 20,
    rsi: { enabled: false, lines: [{ label: "RSI6", period: 6, color: "#D81B60", visible: true }, { label: "RSI12", period: 12, color: "#1976D2", visible: true }, { label: "RSI24", period: 24, color: "#F9A825", visible: true }] },
    kdjP: { rsv: 9, short: 3, long: 21 }, macdP: { fast: 12, slow: 26, signal: 9 },
    amvC: { amv: "#ff5b5b", ma: "#ffd166", white: "" },
    paneOrder: ["amount", "amv", "mf", "kdj", "brick", "macd", "rsi"]
  };
  function cloneCfg(x) { return JSON.parse(JSON.stringify(x)); }
  // 2026-10-07 主人定：指标改「双模板」（指标①/②），各存一套完整主图+副图配置。
  //   活动模板镜像：DEFAULTS.main / DEFAULTS.sub 始终指向当前模板对象 → 现有 30+ 处引用零改动。
  var DEFAULTS = {
    tpl: { active: 0, saved: [{ main: cloneCfg(MAIN_DEFAULT), sub: cloneCfg(SUB_DEFAULT) },
                              { main: cloneCfg(MAIN_DEFAULT), sub: cloneCfg(SUB_DEFAULT) }] },
    // paneRatios（副图窗高比例）按周期隔离（2026-10-12）：d/w/t 各一键；
    //   **分钟五档共用 m 键**（主人拍板⑥：档间切换无需隔离）；旧结构读侧迁移（migratePaneRatios）。
    tools: { chips: false, adjust: true, paneRatios: { d: [], w: [], t: [], m: [] }, bs: true, cost: false, tpsl: false, tpslOp: 0.35, dn: false },
    // 多空背景带（2026-11-08 v2）：on 开关 + levels 多选 —— 二级/三级/个股可同时开，各自一色、同心套柱。
    bg: { on: false, levels: { l2: true, l3: false, stock: false } }
  };
  DEFAULTS.main = DEFAULTS.tpl.saved[0].main;
  DEFAULTS.sub = DEFAULTS.tpl.saved[0].sub;
  var MAIN_DEFS = [
    { key: "defaultTrend", name: "默认均线", desc: "系统短线与长线趋势" },
    { key: "ma", name: "MA", desc: "简单移动平均线" },
    { key: "ma2", name: "MA · B组", desc: "第二组简单移动平均线" },
    { key: "boll", name: "布林带", desc: "上轨、中轨与下轨" },
    // 2026-10-26：新指标（默认关）
    { key: "supertrend", name: "超级趋势", desc: "ATR 通道棘轮带与翻转点" },
    { key: "chanlun", name: "缠论", desc: "笔、线段与中枢框" }
  ];
  var SUB_DEFS = [
    { key: "amount", name: "成交额", desc: "成交额柱及 MA10、MA20" },
    { key: "amv", name: "活跃市值", desc: "活跃市值 + MA10 + 白线" },
    { key: "mf", name: "主力动向", desc: "主力资金柱 + 主买细柱 + 双占比 + Q（仅日线）" },
    { key: "kdj", name: "KDJ", desc: "随机指标与超买超卖参考线" },
    { key: "brick", name: "砖形图", desc: "趋势反转与连续方向提示" },
    { key: "macd", name: "MACD", desc: "DIF、DEA 与柱状动能" },
    { key: "rsi", name: "RSI", desc: "相对强弱指标（6/12/24）" }
  ];
  // 副图清单归一（2026-10-16）：**历史设置的 paneOrder 不含后加副图键（如 mf）**。
  //   根因：deepAssign 对数组是**直接覆盖**，旧设置会把新增副图整体顶掉 ⇒ 硬刷新也看不到新项。
  //   口径：先剔未知键（保原顺序），再按 SUB_DEFS 顺序补回缺项（幂等）。
  function reconcileSubOrder() {
    var o = DEFAULTS.sub.paneOrder;
    if (!Array.isArray(o)) { DEFAULTS.sub.paneOrder = SUB_DEFS.map(function (d) { return d.key; }); return; }
    var known = {};
    SUB_DEFS.forEach(function (d) { known[d.key] = 1; });
    var kept = o.filter(function (k) { return known[k]; });
    SUB_DEFS.forEach(function (d) { if (kept.indexOf(d.key) < 0) kept.push(d.key); });
    if (kept.length !== o.length || kept.some(function (k, i) { return k !== o[i]; })) DEFAULTS.sub.paneOrder = kept;
  }
  // 主图配置归一（2026-10-26，同 reconcileSubOrder 口径：缺什么补什么，幂等）：
  //   **旧 localStorage 里没有 supertrend/chanlun 键**（deepAssign 只覆盖已存在的键，不会新建）
  //   ⇒ 加载后 DEFAULTS.main.supertrend === undefined ⇒ buildMain/renderMainList 直接抛错。
  //   处理：以 MAIN_DEFAULT 为模板逐字段补齐（已存在的值一个不动，包括 enabled）。
  function reconcileMainKeys() {
    Object.keys(MAIN_DEFAULT).forEach(function (k) {
      if (k === "mainOrder") return;
      if (!DEFAULTS.main[k] || typeof DEFAULTS.main[k] !== "object") { DEFAULTS.main[k] = cloneCfg(MAIN_DEFAULT[k]); return; }
      // 旧值已存在 → 只补齐它缺的子字段（幂等；不覆盖用户设置）
      Object.keys(MAIN_DEFAULT[k]).forEach(function (f) {
        if (DEFAULTS.main[k][f] === undefined) DEFAULTS.main[k][f] = cloneCfg(MAIN_DEFAULT[k][f]);
      });
    });
  }
  function subOn(key, bars) {
    if (key === "rsi") return DEFAULTS.sub.rsi.enabled;
    if (!DEFAULTS.sub[key]) return false;
    // 2026-10-12 主人拍板：活跃市值副图只在**日线**生效——周线 amv 全空（stock_amv 是日序，
    //   周线不聚合）被数据守卫静默跳过 ⇒ 周线窗数与日线不一致 → 窗高占比对不上（主人报
    //   「周线副图高度无法保存」同链路根因）。分钟档同样无日序数据，一并挡掉。
    if (key === "amv" && cur.period !== "d") return false;
    if (key === "amv" && bars && !bars.some(function (b) { return b.amv != null; })) return false;
    // 2026-10-16 主力动向：公式注明「建议用于日线」，故仅日线；**无 L2 覆盖不隐藏整项**——
    //   本项只要日线就列出/建 pane，数据全 null 时由 pane 内注「不可用」（见 buildSubsPlan）。
    if (key === "mf" && cur.period !== "d") return false;
    // 2026-10-19：板块/概念指数无个股 L2 口径 → 主力动向整项不列（不显示「该股无 L2」误导文案）
    if (key === "mf" && cur.isIndex) return false;
    return true;
  }

  // ================= LC 图元（照抄 tckx） =================
  function makePrimitive(drawFn) {
    var S = { chart: null, series: null, requestUpdate: null, bars: null };
    var view = { renderer: function () { return { draw: function (target) { if (S.chart && S.series) drawFn(target, S); } }; } };
    return {
      prim: {
        attached: function (p) { S.chart = p.chart; S.series = p.series; S.requestUpdate = p.requestUpdate; },
        detached: function () { S.chart = null; S.series = null; },
        paneViews: function () { return [view]; }
      },
      S: S
    };
  }
  // LC v5 坑：createSeriesMarkers 图元会向所属 series 注入 autoscale margins（实测 above/below≈27），
  // 把该 pane 的价格范围额外撑大 ~30%，表现为「副图永远填不满、空着一条」。
  // 统一剥离 margins，只保留数据范围，留白交给 pane 的 scaleMargins 控制。
  function tightAutoscale(s) {
    try {
      s.applyOptions({ autoscaleInfoProvider: function (orig) {
        var r = orig();
        if (!r || !r.priceRange) return r;
        return { priceRange: r.priceRange, margins: { above: 0, below: 0 } };
      }});
    } catch (e) {}
    return s;
  }
  function barSpacing(ts) { var a = ts.logicalToCoordinate(0), b = ts.logicalToCoordinate(1); return (a == null || b == null) ? 6 : Math.abs(b - a); }
  function isHollow(b, prevClose) { return prevClose != null && ((b.close < b.open && b.close > prevClose) || (b.close > b.open && b.close < prevClose)); }
  // 成交额副图的空心柱（2026-10-28 主人定）：阳线柱透明填充 + 涨色描边，与主图空心 K 线一致；
  //   不再只标记跳空（跳空信息主图已有）。阴线仍实心，不描边。
  // 成交额副图柱（2026-11-02 主人给的通达信「成交量分析副图」公式重做）
  //
  // 规则（照公式逐条，数据源仍用 **amount**）：
  //   ① 涨停 → 空心金　② 跌停 → 实心紫
  //   ③ 假阴真阳（收<开但高于昨收）→ 空心绿 + 高 0.80~0.97 段实心红
  //      假阳真阴（收>开但低于昨收）→ 空心红 + 高 0.80~0.97 段实心绿
  //   ④ 普通阳（收≥开 且 收≥昨收 且非涨停）→ 实心红；普通阴（收≤开 且 收≤昨收 且非跌停）→ 实心绿；
  //      平盘（收=昨收 且 收=开）→ 空心灰
  //   ⑤ 半量（量比≤ 0.51）→ 柱体半高处一条灰横条（即原公式的 V/2×0.98~1.02）
  //      倍量（量比≥ 1.8 且（收≥开 或 收≥昨收））→ 昨量高度一条红横条
  //      倍倍量（本日与昨日都倍量）→ 前日量高度再加一条红横条
  //
  // 不做的：「总量: VOL/10000」是 NODRAW 不画；涨跌停用「昨收 × 比例 → 四舍五入到分 → 0.998 容差」重算，
  //   不做原式的 CODELIKE/USHK 港股分支（本系统只画 A 股）；ST 的 5% 判定本仓无 ST 标记，未纳入。
  // 颜色透明度统一走 SUB_BAR_ALPHA（与改动前一致，2026-10-30 主人定的柱体亮度）。
  // 活跃市值排列染色（2026-11-02 主人）：
  //   空头（活跃市值在 ma10 与白线之下）→ 绿；多头（在两条均线之上）→ 红；
  //   夹在 ma10 与白线之间 → 按 (amv − 下沿)/(上沿 − 下沿) 在红绿之间线性插值。
  //   不看均线自身的先后顺序：只看活跃市值相对这两条线的**上下位置**。
  function _hex2rgb(h) {
    h = String(h || "").replace("#", "");
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    var n = parseInt(h, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function _mixColor(cLo, cHi, t) {
    var a = _hex2rgb(cLo), b = _hex2rgb(cHi);
    return "rgb(" + Math.round(a[0] + (b[0] - a[0]) * t) + ","
      + Math.round(a[1] + (b[1] - a[1]) * t) + ","
      + Math.round(a[2] + (b[2] - a[2]) * t) + ")";
  }
  function amvColorAt(amv, ma10, white, cUp, cDown) {
    if (amv == null || ma10 == null || white == null) return null;
    var lo = Math.min(ma10, white), hi = Math.max(ma10, white);
    var span = hi - lo;
    if (!(span > 0)) return amv >= hi ? cUp : cDown;
    var t = (amv - lo) / span;
    if (t <= 0) return cDown;
    if (t >= 1) return cUp;
    return _mixColor(cDown, cUp, t);
  }
  function drawAmvColor(target, S) {
    var ts = S.chart.timeScale();
    if (!ts || !S.times) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      ctx.save();
      ctx.lineWidth = Math.max(1, Math.round(2 * hr));
      ctx.lineJoin = "round"; ctx.lineCap = "round";
      for (var i = 1; i < S.times.length; i++) {
        var a = S.amv[i - 1], b = S.amv[i];
        if (a == null || b == null) continue;
        var col = amvColorAt(b, S.ma10[i], S.white[i], S.cUp, S.cDown);
        if (!col) col = amvColorAt(a, S.ma10[i - 1], S.white[i - 1], S.cUp, S.cDown);
        if (!col) continue;
        var x1 = ts.timeToCoordinate(S.times[i - 1]), x2 = ts.timeToCoordinate(S.times[i]);
        if (x1 == null || x2 == null) continue;
        var y1 = S.series.priceToCoordinate(a), y2 = S.series.priceToCoordinate(b);
        if (y1 == null || y2 == null) continue;
        ctx.strokeStyle = col;
        ctx.beginPath();
        ctx.moveTo(Math.round(x1 * hr), Math.round(y1 * vr));
        ctx.lineTo(Math.round(x2 * hr), Math.round(y2 * vr));
        ctx.stroke();
      }
      ctx.restore();
    });
  }
  // 活跃市值历史分位（2026-11-02 主人，口径照 AMVPCT 公式：符号和法）
  //   pct = 50 + 50 × Σsign(x − x[i−k]) / N；N = min(250, 可用根数−1)，不足 20 根不出值。
  //   分母用**实际参与比较的根数**（而不是公式里的 N）—— 左拖加载不足 N 根时不出空档。
  function amvPctCalc(bars) {
    var xs = (bars || []).map(function (b) { return b && b.amv != null ? b.amv : null; });
    var n = xs.length, N = Math.min(250, n - 1);
    var out = new Array(n);
    for (var q = 0; q < n; q++) out[q] = null;
    if (N < 20) return out;
    for (var i = 1; i < n; i++) {
      var x = xs[i];
      if (x == null) continue;
      var kMax = Math.min(N, i), ss = 0, cnt = 0;
      for (var k = 1; k <= kMax; k++) {
        var y = xs[i - k];
        if (y == null) continue;
        cnt++;
        if (x > y) ss += 1; else if (x < y) ss -= 1;
      }
      if (cnt >= 20) out[i] = 50 + 50 * ss / cnt;
    }
    return out;
  }
  // 分位 → 填充色（2026-11-02 三修）：按分位走一条**渐变色带** ——
  //   低分位冷蓝 → 青 → 黄 → 高分位橙红；浓度也随分位（0.10 → 0.26）。
  //   两端都避开“饱和纯红/纯绿”，否则与活跃市值线自身的红绿染色撞在一起。
  var AMV_PCT_STOPS = [
    [0.00, "#3B82F6"],
    [0.35, "#22D3EE"],
    [0.65, "#FACC15"],
    [1.00, "#F97316"]
  ];
  function amvPctFillColor(p) {
    if (p == null || !isFinite(p)) return null;
    var t = Math.max(0, Math.min(1, p / 100));
    var col = AMV_PCT_STOPS[AMV_PCT_STOPS.length - 1][1];
    for (var i = 1; i < AMV_PCT_STOPS.length; i++) {
      var lo = AMV_PCT_STOPS[i - 1], hi = AMV_PCT_STOPS[i];
      if (t <= hi[0]) {
        var f = (hi[0] > lo[0]) ? (t - lo[0]) / (hi[0] - lo[0]) : 0;
        col = _mixColor(lo[1], hi[1], Math.max(0, Math.min(1, f)));
        break;
      }
    }
    return hexToRgba(col, 0.10 + t * 0.16);
  }
  // 分位曲线平滑：n 期 SMA（主人：「做平滑」）。null 不参与，起头不足 n 用可用均值。
  function amvPctSmooth(pct, n) {
    n = n || 3;
    var out = new Array(pct.length);
    for (var i = 0; i < pct.length; i++) {
      if (pct[i] == null) { out[i] = null; continue; }
      var s = 0, c = 0;
      for (var k = Math.max(0, i - n + 1); k <= i; k++) { if (pct[k] != null) { s += pct[k]; c++; } }
      out[i] = c ? s / c : null;
    }
    return out;
  }
  // 活跃市值副图：把历史分位当成一条**隐藏曲线**，曲线下方填色（2026-11-02 主人）。
  //   分位越高 → 曲线越高 → 填充面积越大。
  //   2026-11-08 主人：填充高度**不能跟 K 线走** —— 旧实现把分位换算成 amv 数值再调
  //   priceToCoordinate(vMin/vMax)，而副图价格轴是自动缩放的，拖动/缩放一次映射就变一次，
  //   同一分位填出来的高度跟着变。现改为直接按**本图画布高**比例映射：分位 0 = 窗底、100 = 窗顶。
  function drawAmvPctArea(target, S) {
    var ts = S.chart.timeScale();
    if (!ts || !S.pct) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, bm = arg.bitmapSize;
      var mh = bm.height;
      if (!(mh > 0)) return;
      var base = mh;                              // 底边 = 窗底（原来对齐 amv 最小值坐标，会跟着价格轴跑）
      var Y = function (p) { return mh * (1 - Math.max(0, Math.min(100, p)) / 100); };
      var X = function (i) { var x = ts.logicalToCoordinate(i); return x == null ? null : x * hr; };
      ctx.save();
      var prevX = null, prevY = null;
      for (var i = 0; i < S.pct.length; i++) {
        var p = S.pct[i];
        if (p == null) { prevX = null; prevY = null; continue; }
        var x = X(i), y = Y(p);
        if (x == null || y == null) { prevX = null; prevY = null; continue; }
        if (prevX != null) {
          var col = amvPctFillColor((p + S.pct[i - 1]) / 2);
          if (col) {
            ctx.fillStyle = col;
            ctx.beginPath();
            ctx.moveTo(prevX, base);
            ctx.lineTo(prevX, prevY);
            ctx.lineTo(x, y);
            ctx.lineTo(x, base);
            ctx.closePath();
            ctx.fill();
          }
        }
        // 曲线本身不画（主人：隐藏曲线，只留填充）
        prevX = x; prevY = y;
      }
      ctx.restore();
    });
  }
  function amtLimitPct(code) {
    var c = String(code || "").replace(/\D/g, "");
    if (/^(30|68)/.test(c)) return 0.2;    // 创业板 / 科创板
    if (/^[489]/.test(c)) return 0.3;      // 北交 / 老三板
    return 0.1;                            // 主板（含 ETF）
  }
  function drawAmountBars(target, S) {
    var bars = S.bars, ts = S.chart.timeScale();
    if (!ts || !bars) return;
    var limP = amtLimitPct(S.code), A = SUB_BAR_ALPHA;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var sp = barSpacing(ts), bw = Math.max(1, Math.round(sp * hr * 0.9));
      var y0 = S.series.priceToCoordinate(0);
      if (y0 == null) return;
      var base = Math.round(y0 * vr);
      var ypix = function (v) { var y = S.series.priceToCoordinate(v == null ? 0 : v); return y == null ? null : Math.round(y * vr); };
      var half = Math.floor(bw / 2);
      ctx.save();
      ctx.lineWidth = Math.max(1, Math.round(hr));
      var fill = function (x, top, hgt, col) {          // 一律走 A（70% 亮度），不直接拿原色
        ctx.fillStyle = hexToRgba(col, A);
        ctx.fillRect(x, top, bw, Math.max(1, hgt));
      };
      var stroke = function (x, top, hgt, col) {
        ctx.strokeStyle = hexToRgba(col, A);
        ctx.strokeRect(x, top, bw, Math.max(1, hgt));
      };
      var band = function (x, vHi, vLo, col) {        // 两根高度之间的横条（如 0.97V~0.80V、昨量×1.02）
        var yH = ypix(vHi), yL = ypix(vLo);
        if (yH == null || yL == null) return;
        fill(x, Math.min(yH, yL), Math.abs(yL - yH), col);
      };
      for (var i = 0; i < bars.length; i++) {
        var b = bars[i], prev = i > 0 ? bars[i - 1] : null;
        var x = ts.timeToCoordinate(b.time);
        if (x == null) continue;
        var left = Math.round(x * hr) - half;
        var v = b.amount == null ? 0 : b.amount;
        var top = ypix(v);
        if (top == null) continue;
        var h = Math.max(1, base - top);
        // 虚拟成交量（2026-11-05）：今日最后一根画到预估全天量的虚影柱（虚线框 + 浅填）
        if (S.virt && i === S.virt.idx && v > 0) {
          var yv = ypix(v / S.virt.p);
          if (yv != null && yv < top - 1) {
            ctx.save();
            ctx.fillStyle = hexToRgba(pal.line2, 0.16);
            ctx.fillRect(left, yv, bw, Math.max(1, base - yv));
            ctx.setLineDash([Math.max(2, Math.round(3 * hr)), Math.max(2, Math.round(3 * hr))]);
            ctx.strokeStyle = hexToRgba(pal.line2, 0.85);
            ctx.lineWidth = Math.max(1, Math.round(hr));
            ctx.strokeRect(left, yv, bw, Math.max(1, base - yv));
            ctx.restore();
          }
        }
        var pc = prev ? prev.close : null;
        var zt = false, dt = false;
        if (pc != null && pc > 0) {
          var ztp = Math.round(pc * (1 + limP) * 100) / 100;
          var dtp = Math.round(pc * (1 - limP) * 100) / 100;
          zt = b.close >= ztp * 0.998;
          dt = b.close <= dtp * 1.001;
        }
        var fakeBear = (b.close < b.open) && pc != null && b.close > pc;   // 假阴真阳
        var fakeBull = (b.close > b.open) && pc != null && b.close < pc;   // 假阳真阴
        if (zt) { stroke(left, top, h, pal.amtGold); }
        else if (dt) { fill(left, top, h, pal.amtPurple); }
        else if (fakeBear) {
          stroke(left, top, h, pal.amtGreen);
          band(left, v * 0.97, v * 0.80, pal.amtRed);
        } else if (fakeBull) {
          stroke(left, top, h, pal.amtRed);
          band(left, v * 0.97, v * 0.80, pal.amtGreen);
        } else if (b.close === pc && b.close === b.open) {
          stroke(left, top, h, pal.amtGray);
        } else if (b.close >= b.open && pc != null && b.close >= pc) {
          stroke(left, top, h, pal.amtRed);          // 普通阳：公式 empty=-3 → 空心柱（主人 2026-11-02 明确）
        } else if (b.close <= b.open && pc != null && b.close <= pc) {
          fill(left, top, h, pal.amtGreen);          // 普通阴：empty=0 → 实心柱
        } else {
          if (b.close >= b.open) stroke(left, top, h, pal.amtRed);
          else fill(left, top, h, pal.amtGreen);
        }
        // ⑤ 量能标记（叠在柱上）
        if (prev && prev.amount != null && prev.amount > 0) {
          var ratio = v / prev.amount;
          if (ratio <= 0.51) band(left, v * 0.49, v * 0.51, pal.amtGray);            // 半量
          var isDouble = ratio >= 1.8 && (b.close >= b.open || (pc != null && b.close >= pc));
          if (isDouble) band(left, prev.amount * 1.02, prev.amount, pal.amtRed);      // 倍量
          if (isDouble && i > 1 && bars[i - 1].amount != null) {                     // 倍倍量
            var pv = bars[i - 1], pp = i > 1 ? bars[i - 2] : null;
            if (pp && pp.amount != null && pp.amount > 0 && pv.amount / pp.amount >= 1.8
                && (pv.close >= pv.open || (pp.close != null && pv.close >= pp.close))) {
              band(left, pp.amount * 1.02, pp.amount, pal.amtRed);
            }
          }
        }
      }
      ctx.restore();
    });
  }
  // 主力动向·主买细柱（2026-10-16）：公式 STICKLINE(...,0,主动买入*0.7*0.0001,0.1,0)
  //   资金柱由 op:"hist" 画；本图元只在同 pane 上叠画「主买×0.7」的细柱。S.vals=主买×0.7。
  function drawMfThin(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.times) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var sp = barSpacing(ts), bw = Math.max(1, Math.round(sp * hr * 0.34)), half = Math.floor(bw * 0.5);
      var y0 = S.series.priceToCoordinate(0); if (y0 === null) return;
      ctx.save(); ctx.fillStyle = S.color || "#00DAE6";
      for (var i = 0; i < S.times.length; i++) {
        var v = S.vals[i]; if (v == null) continue;
        var x = ts.timeToCoordinate(S.times[i]); if (x === null) continue;
        var yT = S.series.priceToCoordinate(v); if (yT === null) continue;
        var vr2 = vr; var cx = Math.round(x * hr) - half;
        var top = Math.round(Math.min(yT, y0) * vr2), h = Math.max(1, Math.round(Math.abs(y0 - yT) * vr2));
        ctx.fillRect(cx, top, bw, h);
      }
      ctx.restore();
    });
  }
  function drawMfNote(target, S) {
    if (!S || !S.text) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio, bm = arg.bitmapSize;
      ctx.save(); ctx.fillStyle = "rgba(200,210,230,0.55)";
      ctx.font = Math.max(9, Math.round(12 * Math.min(hr, vr))) + "px sans-serif";
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(S.text, Math.round(bm.width / 2), Math.round(bm.height / 2));
      ctx.restore();
    });
  }
  function drawAdjust(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.events || !S.events.length) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio, bm = arg.bitmapSize;
      var r = Math.max(5, Math.round(7 * Math.min(hr, vr))), pad = Math.max(2, Math.round(3 * vr)), y = bm.height - pad - r;
      ctx.save(); ctx.font = Math.max(8, Math.round(9 * vr)) + "px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (var i = 0; i < S.events.length; i++) {
        var e = S.events[i]; var x = ts.timeToCoordinate(e.time); if (x === null) continue; var vx = Math.round(x * hr);
        ctx.fillStyle = "#7C3AED"; ctx.beginPath(); ctx.arc(vx, y, r, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = "#FFFFFF"; ctx.fillText("复", vx, y + Math.round(vr * 0.5));
      }
      ctx.restore();
    });
  }
  // 日分割虚线 + 日期标注（分时用）：S.days = [{time, label}]
  function drawDayDivider(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.days || !S.days.length) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio, bm = arg.bitmapSize;
      ctx.save();
      ctx.strokeStyle = pal.dim; ctx.lineWidth = Math.max(1, Math.round(hr));
      if (ctx.setLineDash) ctx.setLineDash([4 * hr, 4 * hr]);
      ctx.fillStyle = pal.dim; ctx.font = Math.max(9, Math.round(10 * vr)) + "px sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "top";
      for (var i = 0; i < S.days.length; i++) {
        var d = S.days[i]; var x = ts.timeToCoordinate(d.time); if (x == null) continue; var vx = Math.round(x * hr);
        ctx.beginPath(); ctx.moveTo(vx, 0); ctx.lineTo(vx, bm.height); ctx.stroke();
        if (d.label) ctx.fillText(d.label, vx + Math.round(3 * hr), Math.round(2 * vr));
      }
      ctx.restore();
    });
  }
  // ================= 多空背景带 v2（2026-11-08 主人选型：逐日光柱） =================
  // 口径：三层（二级行业 / 三级行业 / 个股）**可同时显示**，各自一色、同心套柱；多空强弱用**柱高**表达。
  //   · 多头（多=1 / 偏多=0.55）柱自主图**底缘向上长**；空头（空=-1 / 偏空=-0.55）自主图**顶缘向下垂**。
  //   · 柱宽按层套：个股最宽、二级最窄（窄的叠在上面才看得见）；柱内自根部到尖端渐隐，尖端 α=0。
  //   · 四态是离散值，经 5 日滑动平滑成丘陵 —— **不造更细的强度、不加新数据源**。
  // 为何放弃通高色块（2026-11-08 主人：「像天空与大地一样自然地融为一体」）：
  //   连续色块无论怎么羽化都会被读成「贴上去的矩形」——画面里只要存在直角就成立。拆成一根根柱子后，
  //   段与段之间天然断开，没有连续边可切；柱顶 α 收到 0，也看不到轮廓。
  var BG_LEVELS = [
    { key: "stock", color: "bgStock", widthK: 0.86, alpha: 0.105 },
    { key: "l3",    color: "bgL3",    widthK: 0.70, alpha: 0.125 },
    { key: "l2",    color: "bgL2",    widthK: 0.52, alpha: 0.150 }
  ];
  var BG_AMP = 0.55, BG_BASE = 0.06;   // 柱高 = (基准 + 幅度 × |强度|) × 主图高
  var BG_MH = 0;                       // 主图 pane 高的最后一个**有效**值（CSS px），防中间态跳变
  // 有符号强度序列的滑动平滑（窗口内取均值；两端不补零，只算可用窗口）
  function smoothSigned(arr, win) {
    var out = [], half = Math.max(0, Math.floor(win / 2)), i, k, s, c;
    for (i = 0; i < arr.length; i++) {
      s = 0; c = 0;
      for (k = i - half; k <= i + half; k++) { if (k >= 0 && k < arr.length) { s += arr[k]; c++; } }
      out.push(c ? s / c : 0);
    }
    return out;
  }
  function drawBgBand(target, S) {
    var chart = S.chart, ts = chart && chart.timeScale();
    var bars = S.bars, levels = S.levels || BG_LEVELS;
    if (!ts || !bars || !S.layers) return;
    // 逐日状态 → 有符号强度 → 平滑（一次算好，绘制时只查表）
    var series = [], li, i;
    for (li = 0; li < levels.length; li++) {
      var doc = S.layers[levels[li].key], items = doc && doc.items;
      if (!items) { series.push(null); continue; }
      var raw = new Array(bars.length);
      for (i = 0; i < bars.length; i++) {
        var b = bars[i] || {};
        var d8 = String(b.t8 || b.t || b.date || "").replace(/\D/g, "").slice(0, 8);
        var st = items[d8];
        raw[i] = (st === "多") ? 1 : (st === "偏多") ? 0.55 : (st === "偏空") ? -0.55 : (st === "空") ? -1 : 0;
      }
      series.push(smoothSigned(raw, 5));
    }
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio, bm = arg.bitmapSize;
      // 柱高基准 = 主图 pane 高（CSS px）。两个坑：
      //   ① 不能用 bm.height —— 本图元虽挂在主图 series 上，不给的 bitmap 空间仍是**整张图**
      //     （含副图），实测柱子会穿透到成交额/主力资金去。
      //   ② 不能直接取 panes()[0].getHeight() —— 副图尚未布局完成时它返回中间态
      //     （实测初始 534.4、铺开后 328.8），每次重绘不同值 → 柱高随 K 线移动跳变。
      // 故：只在「所有 pane 都有正高度」的有效帧更新，其余帧沿用上一个有效值。
      var paneH = 0;
      try {
        var ps = chart.panes();
        if (ps && ps.length) {
          var ready = true;
          for (var pi = 1; pi < ps.length; pi++) { if (!(ps[pi].getHeight() > 0)) { ready = false; break; } }
          if (ready) paneH = ps[0].getHeight() || 0;
        }
      } catch (e) { paneH = 0; }
      if (paneH > 0) BG_MH = paneH;
      var mh = (BG_MH || paneH) * vr;
      if (!(mh > 0)) return;   // 还没拿到有效画布高度，本帧不画
      var spacing = barSpacing(ts) * hr;
      for (var lj = 0; lj < levels.length; lj++) {
        var L = levels[lj], sv = series[lj];
        if (!sv) continue;
        var col = pal[L.color] || L.color;
        // 柱宽必须留出缝隙，否则密视口下相邻柱粘连 = 又变回色块（2026-11-08）
        var w = Math.max(1, Math.min(Math.round(spacing * L.widthK), Math.round(spacing) - 2));
        for (var k = 0; k < bars.length; k++) {
          var v = sv[k];
          if (!v || Math.abs(v) < 0.04) continue;
          var x = ts.logicalToCoordinate(k);
          if (x == null) continue;
          var bx = Math.round(x * hr);
          if (bx < -w || bx > bm.width + w) continue;
          var h = (BG_BASE + BG_AMP * Math.abs(v)) * mh;
          var y0 = (v > 0) ? mh : 0;          // 根部：多头在主图底、空头在主图顶
          var y1 = (v > 0) ? (mh - h) : h;    // 尖端
          var g = ctx.createLinearGradient(0, y0, 0, y1);
          g.addColorStop(0, hexToRgba(col, L.alpha));
          g.addColorStop(0.55, hexToRgba(col, L.alpha * 0.45));
          g.addColorStop(1, hexToRgba(col, 0));
          ctx.fillStyle = g;
          ctx.fillRect(bx - w / 2, Math.min(y0, y1), w, Math.abs(y1 - y0));
        }
      }
    });
  }
  // ================= 动能K 染色（2026-11-02 主人） =================
  // 口径正本：主人提供的通达信主图原文；内核 20 行同 jrx_momentum.py::calc_jrx。
  // 三个口径决定（与 panel-v2 回退版 indicators.js::dongneng 是同一份说明，
  //   两边**独立实现**、由 fixture 对拍保证一致，不共享代码——两套 UI 打包方式不同）：
  //   ① 大哥黄/趋势白**自算**（MA 窗口不足用可用窗口，对齐通达信），不读 kd.yellow/white。
  //   ② 换手率条件恒真：原稿 DYNAINFO(35)*100>1.5，现行通达信 35=卖二价、换手率是 37，
  //      原版这条从未真正过滤过 —— 复刻实际行为，不擅自加严。
  //   ③ MINL 按原稿字面（X1/X2 同一条 BARSLASTS）塌缩为单支撑；它只喂背景色。
  // 纯计算，不碰 DOM；出参与 kd 等长。
  function dnOk(x) { return typeof x === "number" && isFinite(x); }
  function dnSma(x, n, m) {
    var out = new Array(x.length), s = 0, i;
    for (i = 0; i < x.length; i++) out[i] = null;
    while (s < x.length && !dnOk(x[s])) s++;
    if (s >= x.length) return out;
    out[s] = x[s];
    var a = m / n;
    for (i = s + 1; i < x.length; i++) {
      if (out[i - 1] === null || !dnOk(x[i])) continue;
      out[i] = a * x[i] + (1 - a) * out[i - 1];
    }
    return out;
  }
  function dnEma(x, n) {
    var out = new Array(x.length), a = 2 / (Math.max(1, n) + 1), prev = null, i;
    for (i = 0; i < x.length; i++) {
      if (!dnOk(x[i])) { prev = null; out[i] = null; continue; }
      prev = (prev === null) ? x[i] : prev + a * (x[i] - prev);
      out[i] = prev;
    }
    return out;
  }
  // 窗口满 n 且全有效（对齐 pandas rolling(n) 默认 min_periods=n）
  function dnRollFull(x, n, isMax) {
    var out = new Array(x.length), N = Math.max(1, Math.floor(n)), i, k, v, best, bad;
    for (i = 0; i < x.length; i++) out[i] = null;
    for (i = N - 1; i < x.length; i++) {
      best = null; bad = false;
      for (k = i - N + 1; k <= i; k++) {
        v = x[k];
        if (!dnOk(v)) { bad = true; break; }
        if (best === null || (isMax ? v > best : v < best)) best = v;
      }
      if (!bad) out[i] = best;
    }
    return out;
  }
  // min_periods=1、跳过无效值，可用 shift 右移（对应 REF(MA(X,n),1)）
  function dnRollStep(x, n, kind, shift) {
    var out = new Array(x.length), N = Math.max(1, Math.floor(n)), sh = shift || 0, i, k, v, e, cnt, sum, best;
    for (i = 0; i < x.length; i++) out[i] = null;
    for (i = 0; i < x.length; i++) {
      e = i - sh; if (e < 0) continue;
      cnt = 0; sum = 0; best = null;
      for (k = Math.max(0, e - N + 1); k <= e; k++) {
        v = x[k]; if (!dnOk(v)) continue;
        cnt++; sum += v; if (best === null || v > best) best = v;
      }
      if (!cnt) continue;
      out[i] = (kind === "mean") ? (sum / cnt) : (kind === "sum" ? sum : best);
    }
    return out;
  }
  // HHVBARS：N 周期内最大量距今天数；同值取最近一次；不足 N 根用可用窗口
  function dnHhvBars(x, n) {
    var out = new Array(x.length), N = Math.max(1, Math.floor(n)), i, k, v, best, bj, lo;
    for (i = 0; i < x.length; i++) out[i] = null;
    for (i = 0; i < x.length; i++) {
      lo = Math.max(0, i - N + 1); best = null; bj = -1;
      for (k = i; k >= lo; k--) {
        v = x[k]; if (!dnOk(v)) continue;
        if (best === null || v > best) { best = v; bj = k; }
      }
      if (bj >= 0) out[i] = i - bj;
    }
    return out;
  }
  /**
   * 动能K 全套算子。kd = toKLineData 产物（open/high/low/close/volume）。
   * 返回 { base, xd, sig }，全部与 kd 等长；sig 为布尔数组。
   */
  function dongnengCalc(kd) {
    var L = (kd && kd.length) ? kd.length : 0;
    if (!L) return { base: [], xd: [], sig: [], bg: [] };
    var o = [], h = [], lo = [], c = [], v = [], i;
    for (i = 0; i < L; i++) {
      var b = kd[i] || {};
      o.push(dnOk(b.open) ? b.open : null);
      h.push(dnOk(b.high) ? b.high : null);
      lo.push(dnOk(b.low) ? b.low : null);
      c.push(dnOk(b.close) ? b.close : null);
      v.push(dnOk(b.volume) ? b.volume : null);
    }
    var lc = [], diff = [], k1, k2;
    for (i = 0; i < L; i++) {
      lc.push(i > 0 ? c[i - 1] : null);
      diff.push(dnOk(c[i]) && dnOk(lc[i]) ? c[i] - lc[i] : null);
    }
    var maxZero = [], absDiff = [];
    for (i = 0; i < L; i++) {
      maxZero.push(dnOk(diff[i]) ? Math.max(diff[i], 0) : null);
      absDiff.push(dnOk(diff[i]) ? Math.abs(diff[i]) : null);
    }
    var sma1 = dnSma(maxZero, 3, 1), sma2 = dnSma(absDiff, 3, 1), rsi3 = [];
    for (i = 0; i < L; i++) {
      rsi3.push((sma1[i] === null || sma2[i] === null) ? null : (sma2[i] === 0 ? 0 : sma1[i] / sma2[i] * 100));
    }
    var llv9 = dnRollFull(lo, 9, false), hhv9 = dnRollFull(h, 9, true), rsv = [];
    for (i = 0; i < L; i++) {
      if (!dnOk(c[i]) || llv9[i] === null || hhv9[i] === null) { rsv.push(null); continue; }
      rsv.push(hhv9[i] === llv9[i] ? 50 : (c[i] - llv9[i]) / (hhv9[i] - llv9[i]) * 100);
    }
    var kVal = dnSma(rsv, 3, 1), dVal = dnSma(kVal, 3, 1), jVal = [], n1 = [], n2 = [];
    for (i = 0; i < L; i++) {
      jVal.push((kVal[i] === null || dVal[i] === null) ? null : 3 * kVal[i] - 2 * dVal[i]);
      n1.push(dnOk(jVal[i]) && i > 0 && dnOk(jVal[i - 1]) ? jVal[i] - jVal[i - 1] : null);
      n2.push(dnOk(rsi3[i]) && i > 0 && dnOk(rsi3[i - 1]) ? rsi3[i] - rsi3[i - 1] : null);
    }
    // V41 PRO 乘数
    var volPrev = [], volRatio = [], isYang = [], sdenom = [], upShadow = [], volMult = [], shadowCoef = [], base = [], xd = [];
    var volSlope = (1.2 - 1.0) / (6.0 - 2.5);
    for (i = 0; i < L; i++) {
      volPrev.push(i > 0 ? v[i - 1] : null);
      volRatio.push((dnOk(v[i]) && dnOk(volPrev[i])) ? (volPrev[i] === 0 ? 1 : v[i] / volPrev[i]) : null);
      isYang.push(Boolean(dnOk(c[i]) && dnOk(o[i]) && dnOk(lc[i]) && c[i] > o[i] && c[i] > lc[i]));
      sdenom.push((dnOk(h[i]) && dnOk(o[i]) && dnOk(lc[i])) ? h[i] - Math.min(o[i], lc[i]) : null);
      upShadow.push(dnOk(sdenom[i]) && dnOk(h[i]) && dnOk(c[i]) ? (sdenom[i] === 0 ? 0 : (h[i] - c[i]) / sdenom[i]) : null);
      var r = volRatio[i];
      var vm = 1;
      if (isYang[i] && dnOk(r) && r >= 2.5) vm = (r >= 6) ? 1.2 : 1.0 + volSlope * (r - 2.5);
      volMult.push(vm);
      shadowCoef.push((isYang[i] && dnOk(upShadow[i])) ? (0.70 - upShadow[i]) * 1.3 : 1);
      base.push((dnOk(n1[i]) && dnOk(n2[i])) ? (n1[i] + n2[i]) / 2 * shadowCoef[i] * volMult[i] : null);
    }
    for (i = 0; i < L; i++) {
      var okx = dnOk(n1[i]) && dnOk(n2[i]) && i > 0 && dnOk(n1[i - 1]) && dnOk(n2[i - 1]);
      var xd3 = okx ? ((n1[i] + n2[i]) - (n1[i - 1] + n2[i - 1])) : null;
      xd.push((isYang[i] && dnOk(xd3) && xd3 > 0) ? xd3 / 2 * shadowCoef[i] * volMult[i] : 0);
    }
    // 选股信号
    var maV3 = dnRollStep(v, 3, "mean", 1), maV10 = dnRollStep(v, 10, "mean", 1);
    var vday = dnHhvBars(v, 30), notGl = [], glFar = [], notGlT = [];
    for (i = 0; i < L; i++) {
      var kk = vday[i], ng = null;
      if (dnOk(kk) && i - kk - 1 >= 0) {
        var cc = c[i - kk], cc1 = c[i - kk - 1], oo = o[i - kk];
        if (dnOk(cc) && dnOk(cc1) && dnOk(oo)) ng = (cc >= cc1 || cc >= oo);
      }
      notGl.push(ng);
      glFar.push(ng === false && dnOk(vday[i]) && vday[i] >= 12);
      notGlT.push(ng === true);
    }
    var ma14 = dnRollStep(c, 14, "mean", 0), ma28 = dnRollStep(c, 28, "mean", 0);
    var ma57 = dnRollStep(c, 57, "mean", 0), ma114 = dnRollStep(c, 114, "mean", 0), dynYellow = [], trend1 = [], trend2 = [];
    for (i = 0; i < L; i++) {
      dynYellow.push((dnOk(ma14[i]) && dnOk(ma28[i]) && dnOk(ma57[i]) && dnOk(ma114[i]))
        ? (ma14[i] + ma28[i] + ma57[i] + ma114[i]) / 4 : null);
    }
    var dynWhite = dnEma(dnEma(c, 10), 10);
    for (i = 0; i < L; i++) {
      var y = dynYellow[i], yp = i > 0 ? dynYellow[i - 1] : null;
      var w = dynWhite[i], wp = i > 0 ? dynWhite[i - 1] : null;
      var c0 = c[i], c1 = i > 0 ? c[i - 1] : null;
      var upY = dnOk(y) && dnOk(yp) && y >= yp * 0.999;
      var upW = dnOk(w) && dnOk(wp) && w >= wp;
      var crossW = dnOk(c0) && dnOk(c1) && dnOk(w) && dnOk(wp) && c0 > w && c1 <= wp;
      var crossY = dnOk(c0) && dnOk(c1) && dnOk(y) && dnOk(yp) && c0 > y && c1 <= yp;
      trend1.push(Boolean(upY || upW || crossW || crossY));
      trend2.push(dnOk(c0) && dnOk(w) ? c0 >= w : false);
    }
    var hhvV40 = dnRollStep(v, 40, "max", 0), hhvC30 = dnRollStep(c, 30, "max", 0);
    var sig = [];
    for (i = 0; i < L; i++) {
      var vv = v[i], vp = volPrev[i], cc0 = c[i], cc1 = i > 0 ? c[i - 1] : null, mm3 = maV3[i], mm10 = maV10[i];
      var v2x = (dnOk(vv) && dnOk(vp) && dnOk(cc0) && dnOk(cc1) && dnOk(mm3) && vp !== 0 && cc1 !== 0 && mm3 !== 0)
        && (vv / vp > 1.8) && (cc0 > cc1) && ((cc0 - cc1) / cc1 * 100 > 3.5) && (vv / mm3 > 1.4);
      var v4x = dnOk(vv) && dnOk(vp) && vp !== 0 && vv / vp > 3.6;
      var v8x = dnOk(vv) && dnOk(vp) && vp !== 0 && dnOk(cc0) && dnOk(o[i]) && vv / vp > 8 && cc0 > o[i];
      var hiOk = (dnOk(base[i]) && base[i] > 30) || (dnOk(xd[i]) && xd[i] > 40);
      var loOk = ((dnOk(base[i]) && base[i] > 13) || (dnOk(xd[i]) && xd[i] > 18))
        && ((dnOk(vv) && dnOk(hhvV40[i]) && vv === hhvV40[i]) || (dnOk(cc0) && dnOk(hhvC30[i]) && cc0 === hhvC30[i]));
      var ek2 = (dnOk(vv) && dnOk(vp) && vv > vp * 1.5) && (dnOk(mm3) && vv > mm3)
        && ((dnOk(base[i]) && base[i] >= 35) || (dnOk(xd[i]) && xd[i] >= 45))
        && trend2[i] && (notGlT[i] || glFar[i]);
      var ek1 = (dnOk(vv) && dnOk(vp) && vv > vp) && (dnOk(mm10) && vv > mm10)
        && ((dnOk(base[i]) && base[i] >= 40) || (dnOk(xd[i]) && xd[i] >= 50))
        && trend1[i] && notGlT[i];
      var v2xek = v2x && (hiOk || loOk) && notGlT[i];
      var v4xek = v4x && ((dnOk(base[i]) && base[i] > 20) || (dnOk(xd[i]) && xd[i] > 20));
      var v8xek = v8x && ((dnOk(base[i]) && base[i] > 10) || (dnOk(xd[i]) && xd[i] > 15));
      sig.push(Boolean(ek1 || ek2 || v2xek || v4xek || v8xek));
    }
    // 背景（超卖蓝底）2026-11-02 按主人裁定**删除**：只保留动能K染色本身；
    //   原公式 DRAWGBK_DIV 那一段（J/RSI3 超卖 + 贴支撑 MINL + 45 日内有信号）连同
    //   只喂它的支撑位计算一并拿掉，不再占渲染开销。
    return { base: base, xd: xd, sig: sig };
  }

  // 动能K 染色图元：信号日开→收 亮红覆盖柱（同通达信 STICKLINE(...,3,0), COLOR3D3DFF）。
  function drawDongneng(target, S) {
    var ts = S.chart.timeScale(), bars = S.bars;
    if (!ts || !bars || !S.sig) return;
    // 柱宽不靠 barSpacing（首/末根不可见时它回退常数，实测会把柱撑成好几根宽）：
    //   用「相邻逻辑坐标中点」定左右边，任一侧不可见才退化到 [±barSpacing/2]。
    function spanAt(i) {
      var x = ts.logicalToCoordinate(i);
      if (x == null) return null;
      var xn = ts.logicalToCoordinate(i + 1), xp = ts.logicalToCoordinate(i - 1);
      var fb = Math.max(1, barSpacing(ts) / 2);
      var l = (xp != null) ? (xp + x) / 2 : ((xn != null) ? x - (xn - x) / 2 : x - fb);
      var r = (xn != null) ? (xn + x) / 2 : ((xp != null) ? x + (x - xp) / 2 : x + fb);
      return { x: x, l: l, r: r };
    }
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var i, sp;
      ctx.save();
      for (i = 0; i < bars.length; i++) {
        if (!S.sig[i]) continue;
        sp = spanAt(i); if (!sp) continue;
        var b = bars[i];
        var yO = S.series.priceToCoordinate(b.open), yC = S.series.priceToCoordinate(b.close);
        if (yO == null || yC == null) continue;
        var wpx = Math.max(2, Math.round((sp.r - sp.l) * hr * 0.92));
        var top = Math.round(Math.min(yO, yC) * vr), hgt = Math.max(2, Math.round(Math.abs(yC - yO) * vr));
        ctx.fillStyle = pal.dnMark;
        ctx.fillRect(Math.round(sp.x * hr) - Math.floor(wpx / 2), top, wpx, hgt);
      }
      ctx.restore();
    });
  }
  var dnPrim = null;
  function detachDongneng() {
    if (dnPrim && sCandle) { try { sCandle.detachPrimitive(dnPrim.prim); } catch (e) {} }
    dnPrim = null;
  }
  function attachDongneng() {
    detachDongneng();
    if (!sCandle || !lastKd || !lastKd.length) return;
    if (!DEFAULTS.tools.dn || cur.period === "t") return;   // 分时不画（分钟档与日/周同口径）
    var res = null;
    try { res = dongnengCalc(lastKd); } catch (e) { res = null; }
    if (!res) return;
    dnPrim = makePrimitive(drawDongneng);
    dnPrim.prim.__kdn = 1;   // 探针/调试识别
    dnPrim.S.bars = lastKd;
    dnPrim.S.sig = res.sig;
    try { sCandle.attachPrimitive(dnPrim.prim); } catch (e) { dnPrim = null; }
  }

  // 买卖点框线图元（纸面=虚线框、实盘=实线框；B/S 字母）。S.markers=[{time,side,mode,color,text}], S.barsByTime
  function drawBsFrame(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.markers || !S.markers.length) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      ctx.save();
      var bw = Math.round(20 * hr), bh = Math.round(16 * vr);
      ctx.font = Math.max(9, Math.round(11 * vr)) + "px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      for (var i = 0; i < S.markers.length; i++) {
        var m = S.markers[i]; var x = ts.timeToCoordinate(m.time); if (x == null) continue;
        var bar = S.barsByTime[m.time]; if (!bar) continue;
        var yHigh = S.series.priceToCoordinate(bar.high), yLow = S.series.priceToCoordinate(bar.low); if (yHigh == null || yLow == null) continue;
        var cx = Math.round(x * hr);
        var cy = m.side === "BUY" ? Math.round(yLow * vr) + Math.round(bh * 0.9) : Math.round(yHigh * vr) - Math.round(bh * 0.9);
        var left = cx - Math.floor(bw / 2), top = cy - Math.floor(bh / 2);
        ctx.strokeStyle = m.color; ctx.lineWidth = Math.max(1, Math.round(hr));
        if (ctx.setLineDash) ctx.setLineDash(m.mode === "paper" ? [4 * hr, 3 * hr] : []);
        ctx.strokeRect(left, top, bw, bh);
        ctx.fillStyle = m.color; ctx.fillText(m.text, cx, cy + Math.round(vr * 0.5));
      }
      ctx.restore();
    });
  }
  // MACD 柱图元（照 tckx：非穿越柱 0.32 宽，穿越柱满宽）
  function drawMacdHist(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.times) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var sp = barSpacing(ts), bw = Math.max(1, Math.floor(sp * hr));
      for (var i = 0; i < S.times.length; i++) {
        var f = S.hist[i]; if (f == null || !isFinite(f)) continue;
        var x = ts.timeToCoordinate(S.times[i]); if (x === null) continue;
        var yb = S.series.priceToCoordinate(f), y0 = S.series.priceToCoordinate(0); if (yb === null || y0 === null) continue;
        var prev = i > 0 ? S.dif[i - 1] : null, cur = S.dif[i], cross = prev != null && cur != null && ((prev < 0 && cur > 0) || (prev > 0 && cur < 0));
        var w = Math.max(1, Math.floor(Math.max(1, bw * (cross ? 1 : 0.32)) / 2) * 2);
        var cx = Math.round(x * hr), y0r = Math.round(y0 * vr), ybr = Math.round(yb * vr), top = Math.min(y0r, ybr), h = Math.max(1, Math.abs(ybr - y0r));
        ctx.fillStyle = f >= 0 ? pal.up : pal.down; ctx.fillRect(cx - Math.floor(w / 2), top, w, h);
      }
    });
  }
  function brickMarkers(bars, brick) {
    var n = [], l = brick.map(function (o, c) { return c > 0 && brick[c - 1] < o ? 1 : 0; });
    for (var o = 2; o < brick.length; o++) { if (!(l[o - 1] === 0 && l[o] === 1)) continue; var u = brick[o] - brick[o - 1], m = brick[o - 2] - brick[o - 1]; if (m > 0 && u > m * 2 / 3) n.push({ time: bars[o].time, position: "aboveBar", color: "#FFD700", shape: "square", size: 0, text: "B" }); }
    var a = 1, dir = null;
    for (var p = 1; p < brick.length; p++) { var c2 = brick[p] > brick[p - 1] ? 1 : brick[p] < brick[p - 1] ? -1 : 0; if (c2 === 0) { a = 1; dir = null; continue; } if (c2 === dir) a++; else { a = 1; dir = c2; } if (a % 4 === 0) n.push({ time: bars[p].time, position: "aboveBar", color: c2 === 1 ? pal.up : pal.down, shape: "square", size: 0, text: String(a) }); }
    return n;
  }
  function kdjMarkers(bars, short, long) { var n = []; for (var a = 0; a < short.length; a++) { var i = short[a], o = long[a]; if (i != null && o != null && i <= 30 && o >= 85) n.push({ time: bars[a].time, position: "belowBar", color: "#00BCD4", shape: "square", size: 0, text: "B" }); } return n; }
  function macdMarkers(bars, dif) { var n = []; for (var l = 1; l < dif.length; l++) { var a = dif[l - 1], i = dif[l]; if (a == null || i == null) continue; if (a < 0 && i > 0) n.push({ time: bars[l].time, position: "belowBar", color: pal.up, shape: "square", size: 0, text: "多" }); else if (a > 0 && i < 0) n.push({ time: bars[l].time, position: "aboveBar", color: pal.down, shape: "square", size: 0, text: "空" }); } return n; }

  // ================= 筹码（照抄 tckx ki()） =================
  function calcChips(bars, idx, win, bins) {
    win = win || 210; bins = bins || 150; var l = bars.length; if (!l) return null;
    var a = (idx == null) ? l - 1 : idx, i0 = Math.max(0, a - win + 1), o = bars.slice(i0, a + 1); if (!o.length) return null;
    var vol = o.map(function (C) { var x = C.volume; return (x != null && isFinite(x) && x > 0) ? x : 0; });
    var sumVol = vol.reduce(function (x, y) { return x + y; }, 0), eq = 1 / o.length;
    var hasTo = o.every(function (C) { return C.turnover != null && isFinite(C.turnover) && C.turnover >= 0; });
    var hi = -Infinity, lo = Infinity;
    for (var t = 0; t < o.length; t++) { if (o[t].high > 0 && o[t].high > hi) hi = o[t].high; if (o[t].low > 0 && o[t].low < lo) lo = o[t].low; }
    if (!isFinite(hi) || !isFinite(lo)) return null;
    var f = Math.max(0.01, (hi - lo) / Math.max(bins - 1, 1)), v = new Float64Array(bins);
    for (var q = 0; q < bins; q++) v[q] = lo + f * q;
    var b = new Float64Array(bins);
    for (var C = 0; C < o.length; C++) {
      var bar = o[C]; var z = bar.open, Q = bar.close, F = bar.high, X = bar.low, R = bar.turnover;
      if (!isFinite(Q) || Q <= 0) continue; if (!isFinite(z) || z <= 0) z = Q; if (!isFinite(F) || F <= 0) F = Q; if (!isFinite(X) || X <= 0) X = Q; if (F < X) { var tmp = F; F = X; X = tmp; }
      var fe = hasTo ? Math.min(1, (R == null ? 0 : R) / 100) : (sumVol > 0 ? vol[C] / sumVol : eq), Fe = 1 - fe;
      for (var k2 = 0; k2 < bins; k2++) b[k2] *= Fe; if (fe <= 0) continue;
      var Re = Math.min(Math.max((z + Q + F + X) / 4, X), F);
      if (Math.abs(F - X) < 1e-12) { var kk = Math.max(0, Math.min(bins - 1, Math.round((F - lo) / f))); b[kk] += fe / f; continue; }
      var ze = Math.min(bins - 1, Math.floor((F - lo) / f)), pe = Math.max(0, Math.ceil((X - lo) / f)), De = 2 / (F - X);
      for (var k3 = pe; k3 <= ze; k3++) { var W = lo + f * k3; if (W <= Re) b[k3] += (Math.abs(Re - X) < 1e-12) ? De * fe : (W - X) / (Re - X) * De * fe; else b[k3] += (Math.abs(F - Re) < 1e-12) ? De * fe : (F - W) / (F - Re) * De * fe; }
    }
    var sum = 0; for (var k4 = 0; k4 < bins; k4++) sum += b[k4]; if (sum <= 0) return null;
    var close = bars[a].close, w = new Float64Array(bins); for (var k5 = 0; k5 < bins; k5++) w[k5] = b[k5] / sum;
    var win_ = 0; for (var k6 = 0; k6 < bins; k6++) if (v[k6] <= close) win_ += w[k6];
    var g = function (C2) { var s2 = 0; for (var k7 = 0; k7 < bins; k7++) { s2 += b[k7]; if (s2 >= C2) return v[k7]; } return v[bins - 1]; };
    var k50 = g(sum * 0.5), S15 = g(sum * 0.15), A85 = g(sum * 0.85), N5 = g(sum * 0.05), E95 = g(sum * 0.95);
    return { priceBins: Array.from(v), chipPct: Array.from(w), close: close, winner: win_, avgCost: k50, con70: (A85 + S15) > 0 ? (A85 - S15) / (A85 + S15) : 0, con90: (E95 + N5) > 0 ? (E95 - N5) / (E95 + N5) : 0 };
  }
  function drawChips(idx) {
    var cv = $("kchipCanvas"); if (!cv || !chart || !lastBars.length) return;
    var box = $("klineChart"); if (!box) return;
    if (!DEFAULTS.tools.chips) { cv.style.display = "none"; return; }
    // 2026-10-12 主人拍板：筹码只在日/周线显示（分时/分钟档无意义——右侧红蓝柱遮盘）
    if (cur.period !== "d" && cur.period !== "w") { cv.style.display = "none"; return; }
    // 2026-10-19：板块/概念指数无流通股本与换手（筹码分布无定义）→ 不画，避免用成交量凑出假筹码
    if (cur.isIndex) { cv.style.display = "none"; return; }
    _lastChipsIdx = (idx == null ? -1 : idx);   // 记录最近绘制的列（供 redrawChipsAt 去重/数据重载后重算）
    var W = Math.min(150, Math.round(box.clientWidth * 0.18));
    cv.width = W * (window.devicePixelRatio || 1); cv.height = box.clientHeight * (window.devicePixelRatio || 1);
    // 对齐图表区（而非 .kbox 顶）——否则整体上移一个头高，与 K 线不齐
    cv.style.left = (box.offsetLeft + box.clientWidth - W) + "px"; cv.style.top = box.offsetTop + "px"; cv.style.right = "auto";
    cv.style.width = W + "px"; cv.style.height = box.clientHeight + "px"; cv.style.display = "block";
    var ctx = cv.getContext("2d"), dpr = window.devicePixelRatio || 1; ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, box.clientHeight);
    var kd = toKLineData(lastBars);
    var chips = calcChips(kd, (idx == null ? null : idx)); if (!chips) return;   // idx=悬停根（跟光标）；null=末尾根
    var maxPct = Math.max.apply(null, chips.chipPct), n = chips.priceBins.length;
    for (var i = 0; i < n; i++) {
      var y = sCandle.priceToCoordinate(chips.priceBins[i]); if (y == null || y < 0 || y > box.clientHeight) continue;
      var len = maxPct > 0 ? (chips.chipPct[i] / maxPct) * (W - 6) : 0;
      ctx.fillStyle = chips.priceBins[i] <= chips.close ? "rgba(229,57,53,.55)" : "rgba(25,118,210,.55)"; ctx.fillRect(W - 2 - len, y - 1, len, 2);
    }
    var yc = sCandle.priceToCoordinate(chips.close); if (yc != null) { ctx.strokeStyle = "#ffb020"; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(0, yc); ctx.lineTo(W, yc); ctx.stroke(); }
    var ya = sCandle.priceToCoordinate(chips.avgCost); if (ya != null) { ctx.strokeStyle = "#b07bff"; ctx.setLineDash([]); ctx.beginPath(); ctx.moveTo(0, ya); ctx.lineTo(W, ya); ctx.stroke(); }
  }
  // 筹码随光标重绘（idx=悬停列；null=末尾列）；同列不重算（防每 mousemove 重算）
  var _lastChipsIdx = undefined;
  function redrawChipsAt(idx) {
    if (!DEFAULTS.tools.chips) return;
    if (cur.period !== "d" && cur.period !== "w") return;   // 筹码仅日/周（主人拍板）
    var key = (idx == null ? -1 : idx);
    if (key === _lastChipsIdx) return;
    _lastChipsIdx = key;
    try { drawChips(idx); } catch (e) {}
  }

  // ================= 状态 =================
  var pal = null, palSig = "";
  var chart = null, sCandle = null, sYellow = null, sWhite = null;
  var sPrice = null, sAvg = null;
  var mainSeries = { ma: [], ma2: [], boll: [], supertrend: [], chanlun: [] };
  // 2026-10-26：超级趋势翻转点图元 + 缠论中枢图元实例（clearMain 必须一并拆）
  var stDotsPrim = null, chanPrim = null;
  // 缠论线色（正本 PAL：笔=中性肉白、线段=金；任务书要求笔紫、线段金 → 按任务书）
  //   2026-11-08 主人标注 89：「笔是紫色，在暗色环境下不明显」→ 笔从 #7C4DFF 提亮到 #A78BFA（同一色相、亮度上一档，暗底下能看清又不抢主图）。
  //   同条还要求线段中枢「更通透」→ 填充/边框透明度在 drawChanBoxes 里下调。
  var CHAN_PEN_COLOR = "#A78BFA", CHAN_SEG_COLOR = "#F9A825", CHAN_SEG_BOX_COLOR = "#C050FF";
  function chanTint(hex) {
    try {
      var bg = _hex2rgb((pal || {}).card || "#12171f");
      var lum = bg[0] * 0.299 + bg[1] * 0.587 + bg[2] * 0.114;
      if (lum < 128) return hex;              // 深色底：原色不动
      var c = _hex2rgb(hex), k = 0.70;        // 浅底：同色相压深 30%
      return "rgb(" + Math.round(c[0] * k) + "," + Math.round(c[1] * k) + "," + Math.round(c[2] * k) + ")";
    } catch (e) { return hex; }
  }
  function chanPenColor() { return chanTint(CHAN_PEN_COLOR); }
  function chanSegColor() { return chanTint(CHAN_SEG_COLOR); }
  function chanBoxColor() { return chanTint(CHAN_SEG_BOX_COLOR); }
  var subSeries = [], subMarkers = [], subPrims = [], subPanes = 0;
  var _subPaneKeys = null;   // 副图构成指纹（2026-10-12 左拖不闪：preserve 前提是构成不变）
  var bsMarkersApi = null, costLines = [], adjPrim = null, bsPrim = null, dayPrim = null;
  var bgPrim = null, bgData = null, bgReqSeq = 0;   // 多空背景带（2026-10-07）
  var lastBars = [], barsByLcTime = {}, idxByLcTime = {}, lastKd = null, lastInd = null, lastRsi = null, lastAdjEvents = [], lastIntradayCount = 0;
  var cur = {
    code: null, name: "", period: "d", subInd: "amv", lastFetch: 0, forceRefresh: false, list: null, listIdx: -1,
    isIndex: false,   // 2026-10-19：板块/概念指数码（*.TI）→ 仅日/周、无筹码/自选/分钟分时
    trades: [], cost: { paper: null, live: null }, intradayDate: null,
    intraday: { days: [], moreLeft: true, moreRight: false, loading: false, soft: false, anchorDay: null },
    intradayMeta: null,
    // 2026-10-12 分钟周期：minutePick = 药丸左半显示的档（默认 m15，选中后粘住，切回日线也不丢）；
    //   minuteBefore = 分钟档右端游标（'YYYYMMDD'，锚定日+1；null = 最新窗口）。
    minutePick: "m15", minuteBefore: null
  };
  // 2026-10-07：showBS/showCost 改由 DEFAULTS.tools.bs/cost 承载（收进「工具」面板，可持久化）
  var moreLeft = true, loadingMore = false;   // B3：日/周「加载更早」状态
  var _suppressRange = 0;                      // 程序化重绘期间抑制 range-change 触发（防重绘→再触发→死循环）
  var _lastMarkerCount = 0, _clickFired = 0, _clickLastTs = null;
  var drawings = null, rangeArmed = false, rangeDrag = false, rangeA = null, rangeB = null;

  // ================= 图表构建 =================
  function ready() { return !!(LC && typeof LC.createChart === "function"); }
  function setStatus(msg) { var el = $("klineStatus"); if (el) { el.textContent = msg || ""; el.title = msg || ""; } }

  // ================= 图上提示层（2026-10-19 主人） =================
  // 用途：数据源不提供某周期（如板块指数周线）时，直接在**图表区中央**给出明确说明，
  //   而不是只置灰按钮或只写一行状态（图空着像坏了）。有数据时由 hideChartNotice 收掉。
  //   实现：按需建一个 .k-notice 浮层挂在 .kbox 内（与 #klineChart 同尺寸覆盖），纯展示、不接管事件。
  function showChartNotice(title, body) {
    var box = $("klineChart"), host = box && box.parentNode;
    if (!box || !host) return;
    var el = $("kChartNotice");
    if (!el) {
      el = document.createElement("div");
      el.id = "kChartNotice"; el.className = "k-notice";
      host.appendChild(el);
    }
    el.innerHTML = '<div class="kn-t">' + esc(title) + '</div>' +
      '<div class="kn-b">' + String(body || "").split("\n").map(esc).join("<br>") + '</div>';
    el.style.display = "flex";
    // 对齐图表区（相对 .kbox）
    el.style.left = box.offsetLeft + "px";
    el.style.top = box.offsetTop + "px";
    el.style.width = box.clientWidth + "px";
    el.style.height = box.clientHeight + "px";
  }
  function hideChartNotice() {
    var el = $("kChartNotice");
    if (el) { el.style.display = "none"; el.innerHTML = ""; }
  }
  function refreshPalette() { pal = palette(); palSig = palSignature(pal); return pal; }
  function palSignature(p) { return PALETTE_SPEC.map(function (it) { return p[it[0]]; }).join("|"); }
  function chartOptions(p) {
    return {
      layout: { background: { type: "solid", color: "transparent" }, textColor: p.dim, attributionLogo: false, panes: { separatorColor: p.grid, separatorHoverColor: p.grid, enableResize: true } },
      grid: { vertLines: { color: p.grid }, horzLines: { color: p.grid } },
      rightPriceScale: { borderColor: p.grid },
      timeScale: { borderColor: p.grid, rightOffset: 4, barSpacing: 8, minBarSpacing: 0.5, timeVisible: false, secondsVisible: false },
      // 2026-10-30（主人标注 50）：光标虚线原用 p.tag(--card2，卡片次背景色)，深色主题下几乎看不见
      //   → 改用 p.dim（次要文字色），三套主题都跟随。
      crosshair: { mode: LC.CrosshairMode.Normal, vertLine: { color: p.dim, labelBackgroundColor: p.tag, labelVisible: false }, horzLine: { color: p.dim, labelBackgroundColor: p.tag } },
      localization: { locale: "zh-CN" }
    };
  }
  // 2026-10-28（主人标注 46）：阳线改**空心**——填充透明、边框用涨色；阴线保持实心。
  //   borderVisible 必须开，否则空心阳线只剩上下影线看不见。
  function candleOptions(p) {
    return {
      upColor: "rgba(0,0,0,0)", downColor: p.down,
      borderVisible: true, borderUpColor: p.up, borderDownColor: p.down,
      wickUpColor: p.up, wickDownColor: p.down, priceLineVisible: false
    };
  }
  function lineOptions(color, width, extra) {
    var base = { color: color, lineWidth: width || 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    if (extra) { for (var k in extra) if (extra.hasOwnProperty(k)) base[k] = extra[k]; }
    return base;
  }
  function resizeChart() {
    if (!chart) return;
    var el = $("klineChart"); if (!el) return;
    var w = el.clientWidth, h = el.clientHeight;
    if (w > 0 && h > 0) { try { chart.applyOptions({ width: w, height: h }); } catch (e) {} }
  }
  function ensureLegend() {
    if ($("kLegend")) return;
    var box = document.querySelector("#klineModal .kbox"); if (!box) return;
    var d = document.createElement("div");
    d.id = "kLegend";
    d.style.cssText = "position:absolute;left:0;top:0;z-index:3;pointer-events:none;font-size:0.72rem;line-height:1.5;color:var(--dim);text-shadow:0 0 3px var(--card);max-width:80%";
    box.appendChild(d);
  }
  function ensureChart() {
    if (chart) return chart;
    var el = $("klineChart"); if (!el || !ready()) return null;
    if (!pal) refreshPalette();
    var w = el.clientWidth || 800, h = el.clientHeight || 400;
    chart = LC.createChart(el, Object.assign(chartOptions(pal), { width: w, height: h }));
    sCandle = chart.addSeries(LC.CandlestickSeries, candleOptions(pal), 0);
    sYellow = chart.addSeries(LC.LineSeries, lineOptions(pal.line1, 1), 0);
    sWhite = chart.addSeries(LC.LineSeries, lineOptions(pal.white, 1), 0);
    ensureLegend();
    // 2026-10-08 护栏：LC 会在 setData/applyOptions 内部**同步**回放这些回调；回调里一旦抛错，
    //   异常会顺着 LC 调用栈冒出，把整次 renderDaily 打断（副图窗全丢 + 状态栏「渲染失败」）。
    //   统一包一层：回调异常只记日志，绝不外泄给 LC。
    var guard = function (name, fn) { return function (a, b) { try { return fn(a, b); } catch (e) { try { console.warn("[kline_lc] " + name + " 回调异常：", e); } catch (e2) {} } }; };
    try { chart.subscribeCrosshairMove(guard("crosshair", onCrosshairMove)); } catch (e) {}
    try { chart.subscribeClick(guard("click", onChartClick)); } catch (e) {}
    // 2026-11-08 主人：切分时改双击（单击容易误触）。走容器原生 dblclick，见 bindDblClickToIntraday。
    try { bindDblClickToIntraday(el); } catch (e) {}
    try { chart.timeScale().subscribeVisibleLogicalRangeChange(guard("range", onRangeChange)); } catch (e) {}
    try { chart.timeScale().subscribeVisibleLogicalRangeChange(guard("labels", scheduleOwnLabels)); } catch (e) {}
    try { if (window.ResizeObserver) { new ResizeObserver(function () { resizeChart(); renderLegend(); drawChips(); scheduleOwnLabels(); }).observe(el); } } catch (e) {}
    try { window.addEventListener("resize", function () { resizeChart(); renderLegend(); }); } catch (e) {}
    try { el.addEventListener("pointerdown", function () { _viewLock = null; _suppressRange = 0; }); } catch (e) {}   // 用户一操作即松开切周期守卫（锁+懒加载压制）
    // 2026-10-11 修：拖分隔条改窗高 → 松手即存。监听挂 **document**（捕获阶段）——LC 的拖拽走内部
    //   pointer 库 + pointer capture，事件在 #klineChart 内部被消费，挂 el 上会漏捕（原实现）。
    try {
      // 2026-10-12 收窄（同上：切周期在途窗口误存）：只认图表区内的 pointerdown。
      // 2026-10-14 再收窄：① 只认**分隔条附近（±8px）**的 pointerdown——图表区任意点击
      //   （看十字线/点K线）也会 arm；② pointerdown 时快照各窗高，pointerup 时**高度未变**
      //   则视为「点了一下没拖」→ 不写（实测：裸点分隔条也会 arm，撞上在途布局写出脏值）。
      var _paneArmed = false, _paneDownH = null;
      var _capDown = function (e) {
        // 2026-11-02 主人：双击放大态下分隔条**不响应拖动**（缩小后的窗就 30px，
        //   差一个像素就全变了，很容易误触）。捕获阶段直接吞掉，LC 拿不到就不会起拖。
        if (_paneSolo >= 0 && e.target && e.target.closest && e.target.closest("#klineChart")
            && nearPaneSeparator(e.clientY)) {
          try { e.preventDefault(); e.stopPropagation(); } catch (e2) {}
          _paneArmed = false; _paneDownH = null;
          return;
        }
        _paneArmed = !!(e.target && e.target.closest && e.target.closest("#klineChart") && nearPaneSeparator(e.clientY));
        _paneDownH = _paneArmed ? paneHeightsNow() : null;
      };
      var _capOnUp = function () {
        if (!_paneArmed) return;
        _paneArmed = false;
        var prev = _paneDownH; _paneDownH = null;
        capturePaneHeights(prev); saveSettings();
      };
      document.addEventListener("pointerdown", _capDown, true);
      document.addEventListener("pointerup", _capOnUp, true);
      document.addEventListener("mouseup", _capOnUp, true);
    } catch (e) {}
    initDrawings(); bindRange(); bindCostDrag(); bindVpLock();
    // 2026-11-02 主人：双击副图把该窗放大（再双击还原）；主图 pane0 不响应。
    //   命中用「鼠标 y 落在哪个窗」判定，不靠 series 命中（副图空白区双击也要生效）。
    try {
      el.addEventListener("dblclick", function (e) {
        var pi = paneIndexAt(e.clientY);
        if (pi <= 0) return;
        e.preventDefault(); e.stopPropagation();
        togglePaneSolo(pi);
      });
    } catch (e) {}
    return chart;
  }

  // 缠论中枢框（2026-10-26）：LC 没有矩形 series → 用现有 makePrimitive 自绘图元（同 drawBgBand 口径）。
  //   S.boxes = [{s,e,zg,zd,kind}]，s/e 为 kd 下标；S.times[i] = lcTime(kd[i].timestamp)。
  //   颜色：线段中枢紫（#C050FF，正本 PAL.pivotSeg）、笔中枢绿（主题 pal.down，正本 PAL.pivotPen）。
  // 三角形标记（bitmap 像素空间）：rx/ry 已按 hr/vr 缩放过
  function chanTri(ctx, x, y, rx, ry, up) {
    ctx.beginPath();
    if (up) { ctx.moveTo(x, y - ry); ctx.lineTo(x - rx, y + ry * 0.65); ctx.lineTo(x + rx, y + ry * 0.65); }
    else { ctx.moveTo(x, y + ry); ctx.lineTo(x - rx, y - ry * 0.65); ctx.lineTo(x + rx, y - ry * 0.65); }
    ctx.closePath();
    ctx.fill();
  }
  // 空心三角（只描边）——未定稿的买卖点用它，与已定稿的实心区分
  function chanTriOutline(ctx, x, y, rx, ry, up) {
    ctx.beginPath();
    if (up) { ctx.moveTo(x, y - ry); ctx.lineTo(x - rx, y + ry * 0.65); ctx.lineTo(x + rx, y + ry * 0.65); }
    else { ctx.moveTo(x, y + ry); ctx.lineTo(x - rx, y - ry * 0.65); ctx.lineTo(x + rx, y - ry * 0.65); }
    ctx.closePath();
    ctx.stroke();
  }
  function drawChanBoxes(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.times) return;
    var hasBoxes = !!(S.boxes && S.boxes.length), hasBands = !!(S.bands && S.bands.length);
    // 2026-11-13 夏天：合并K / 分型 / 买卖点也走本图元 → 任一层有东西就要画
    var hasMerges = !!(S.merges && S.merges.length), hasFrac = !!(S.fractals && S.fractals.length);
    var hasBsp = !!((S.bspSeg && S.bspSeg.length) || (S.bspPen && S.bspPen.length));
    if (!hasBoxes && !hasBands && !hasMerges && !hasFrac && !hasBsp) return;
    // 一根 K 占多少 CSS 像素（跟随缩放；合并矩形宽/三角半径都靠它）
    var slot = 8;
    try {
      var lc0 = ts.logicalToCoordinate(0), lc1 = ts.logicalToCoordinate(1);
      if (lc0 != null && lc1 != null) { var dd = Math.abs(lc1 - lc0); if (dd > 0.2) slot = dd; }
    } catch (e) {}
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var segCol = S.segColor || "#C050FF", penCol = S.penColor || "#089981";
      var upCol = S.upColor || "#ff5b5b", downCol = S.downColor || "#35c97f";
      ctx.save();
      ctx.lineWidth = Math.max(1, Math.round(hr));
      ctx.font = Math.max(8, Math.round(9 * Math.min(hr, vr))) + "px sans-serif";
      ctx.textBaseline = "middle"; ctx.textAlign = "left";
      // ---- 合并K 矩形（正本 draw 第 1 段：红=向上合并、绿=向下合并，浓度 0.14）----
      if (hasMerges) {
        var mw = Math.max(2, Math.min(30, +S.mergeWidth || 14));
        var halfW = Math.min(mw / 2, slot * 0.45);
        for (var mj = 0; mj < S.merges.length; mj++) {
          var mg = S.merges[mj];
          var mt0 = S.times[mg.s], mt1 = S.times[mg.e];
          if (mt0 == null || mt1 == null) continue;
          var mx0 = ts.timeToCoordinate(mt0), mx1 = ts.timeToCoordinate(mt1);
          if (mx0 == null || mx1 == null) continue;
          var myh = S.series.priceToCoordinate(mg.hi), myl = S.series.priceToCoordinate(mg.lo);
          if (myh == null || myl == null) continue;
          var mrx = Math.round((Math.min(mx0, mx1) - halfW) * hr);
          var mrw = Math.max(2, Math.round((Math.abs(mx1 - mx0) + halfW * 2) * hr));
          var mry = Math.round(Math.min(myh, myl) * vr);
          var mrh = Math.max(1, Math.round(Math.abs(myl - myh) * vr));
          ctx.fillStyle = hexToRgba(mg.dir === 1 ? upCol : downCol, 0.14);
          ctx.fillRect(mrx, mry, mrw, mrh);
        }
      }
      // ---- 分型标记（正本 draw 第 2 段：顶=▼ 在高点上方 / 底=▲ 在低点下方；未确认降透明度）----
      if (hasFrac) {
        var fr = Math.max(2.4, Math.min(5, slot * 0.34));
        for (var fj = 0; fj < S.fractals.length; fj++) {
          var fc = S.fractals[fj];
          var ft = S.times[fc.i]; if (ft == null) continue;
          var fx = ts.timeToCoordinate(ft); if (fx == null) continue;
          var fy = S.series.priceToCoordinate(fc.price); if (fy == null) continue;
          var isTop = (fc.kind === "top");
          ctx.globalAlpha = fc.confirmed ? 1 : 0.45;
          ctx.fillStyle = isTop ? upCol : downCol;
          chanTri(ctx, fx * hr, (isTop ? fy - fr * 1.2 : fy + fr * 1.2) * vr, fr * hr, fr * vr, !isTop);
        }
        ctx.globalAlpha = 1;
      }
      // 笔价值区（2026-11-13）：先画极淡色带，再画 POC 虚线；低透明度不遮 K 线实体/影线
      if (hasBands) {
        for (var bi = 0; bi < S.bands.length; bi++) {
          var bd = S.bands[bi];
          var bt0 = S.times[bd.s], bt1 = S.times[bd.e];
          if (bt0 == null || bt1 == null) continue;
          var bx0 = ts.timeToCoordinate(bt0), bx1 = ts.timeToCoordinate(bt1);
          if (bx0 == null || bx1 == null) continue;
          var byT = S.series.priceToCoordinate(bd.vah), byB = S.series.priceToCoordinate(bd.val);
          if (byT == null || byB == null) continue;
          var bCol = (bd.dir === 1 ? (S.bandUp || "#ff5b5b") : (S.bandDown || "#35c97f"));
          var bx = Math.round(Math.min(bx0, bx1) * hr), bw = Math.max(1, Math.round(Math.abs(bx1 - bx0) * hr));
          var by = Math.round(Math.min(byT, byB) * vr), bh = Math.max(1, Math.round(Math.abs(byB - byT) * vr));
          var isConf = bd.confirmed !== false;
          ctx.fillStyle = hexToRgba(bCol, isConf ? 0.055 : 0.032);
          ctx.fillRect(bx, by, bw, bh);
          ctx.save();
          if (!isConf) ctx.setLineDash([Math.round(3 * hr), Math.round(3 * hr)]);
          ctx.strokeStyle = hexToRgba(bCol, isConf ? 0.2 : 0.14);
          ctx.strokeRect(bx + 0.5, by + 0.5, Math.max(1, bw - 1), Math.max(1, bh - 1));
          ctx.restore();
          var py = S.series.priceToCoordinate(bd.poc);
          if (py != null) {
            ctx.save();
            ctx.strokeStyle = hexToRgba(bCol, isConf ? 0.55 : 0.38);
            ctx.lineWidth = Math.max(1, Math.round(hr));
            ctx.setLineDash([Math.round(4 * hr), Math.round(3 * hr)]);
            ctx.beginPath(); ctx.moveTo(bx, Math.round(py * vr)); ctx.lineTo(bx + bw, Math.round(py * vr)); ctx.stroke();
            ctx.restore();
          }
        }
      }
      var boxList = S.boxes || [];
      for (var i = 0; i < boxList.length; i++) {
        var b = boxList[i];
        var t0 = S.times[b.s], t1 = S.times[b.e];
        if (t0 == null || t1 == null) continue;
        var x0 = ts.timeToCoordinate(t0), x1 = ts.timeToCoordinate(t1);
        if (x0 == null || x1 == null) continue;
        var yT = S.series.priceToCoordinate(b.zg), yB = S.series.priceToCoordinate(b.zd);
        if (yT == null || yB == null) continue;
        var col = (b.kind === "seg") ? segCol : penCol;
        var x = Math.round(Math.min(x0, x1) * hr), w = Math.max(1, Math.round(Math.abs(x1 - x0) * hr));
        var y = Math.round(Math.min(yT, yB) * vr), h = Math.max(1, Math.round(Math.abs(yB - yT) * vr));
        // 主人标注 89：线段中枢「有点干扰看图，需要更通透」→ 填充 0.15→0.07、边框 0.85→0.55
        ctx.fillStyle = hexToRgba(col, 0.07);
        ctx.fillRect(x, y, w, h);
        ctx.strokeStyle = hexToRgba(col, 0.55);
        ctx.strokeRect(x + 0.5, y + 0.5, Math.max(1, w - 1), Math.max(1, h - 1));
      }
      // ---- 买卖点标签（正本 draw 第 6 段）：B1/B2/B3/S1/S2/S3 + 左/右档 ----
      //   未定稿（结构还在走、随时可能变）：空心三角 + 虚线标签框 + 文字加 ?，不再只是降透明度
      var drawBspList = function (list) {
        if (!list || !list.length) return;
        ctx.font = "bold " + Math.max(9, Math.round(9 * Math.min(hr, vr))) + "px sans-serif";
        ctx.textAlign = "center";
        for (var bj = 0; bj < list.length; bj++) {
          var ev = list[bj];
          var et = S.times[ev.i]; if (et == null) continue;
          var ex = ts.timeToCoordinate(et); if (ex == null) continue;
          var ey = S.series.priceToCoordinate(ev.price); if (ey == null) continue;
          var isBuy = (ev.side === "buy");
          var bcol = isBuy ? (S.bspBuy || upCol) : (S.bspSell || downCol);
          var br = Math.max(2.4, Math.min(4.5, slot * 0.3));
          var pend = (ev.confirmed === false);
          var cx = ex * hr, cy = (isBuy ? ey + br * 1.8 : ey - br * 1.8) * vr;
          ctx.globalAlpha = pend ? 0.92 : 1;
          ctx.fillStyle = bcol;
          ctx.strokeStyle = bcol;
          ctx.lineWidth = Math.max(1, Math.round(hr * 1.1));
          if (pend) chanTriOutline(ctx, cx, cy, br * hr, br * vr, isBuy);
          else chanTri(ctx, cx, cy, br * hr, br * vr, isBuy);
          var txt = ev.kind + (ev.left ? "左" : "右") + (pend ? "?" : "");
          var tw = ctx.measureText(txt).width + 6 * hr;
          var th = 11 * vr;
          var ty = (isBuy ? ey + br * 2.4 : ey - br * 2.4 - 11) * vr;
          ctx.fillStyle = S.tagBg || "rgba(8,13,26,.92)";
          ctx.fillRect(Math.round(cx - tw / 2), Math.round(ty), Math.round(tw), Math.round(th));
          if (pend) {
            ctx.setLineDash([Math.max(2, Math.round(2 * hr)), Math.max(2, Math.round(2 * hr))]);
            ctx.strokeRect(Math.round(cx - tw / 2) + 0.5, Math.round(ty) + 0.5, Math.max(1, Math.round(tw) - 1), Math.max(1, Math.round(th) - 1));
            ctx.setLineDash([]);
          }
          ctx.fillStyle = bcol;
          ctx.fillText(txt, Math.round(cx), Math.round(ty + th * 0.55));
        }
        ctx.globalAlpha = 1;
      };
      if (S.bspSeg && S.bspSeg.length) drawBspList(S.bspSeg);
      if (S.bspPen && S.bspPen.length) drawBspList(S.bspPen);
      ctx.restore();
    });
  }

  // 超级趋势翻转点（2026-10-26）：**不用 LC.createSeriesMarkers**。
  //   实测：createSeriesMarkers 会向所属 series 注入 autoscale margins（文件内 2026-10-08 已记过：
  //   above/below≈27），把主图价格范围撑大 ~10%（实测同一根 K 线的 low 坐标 137.6px → 123.9px，
  //   蜡烛被压扁）。改走现有 makePrimitive 自绘：无 autoscale 副作用、拆卸零残留。
  function drawStDots(target, S) {
    var ts = S.chart.timeScale(); if (!ts || !S.dots || !S.dots.length) return;
    target.useBitmapCoordinateSpace(function (arg) {
      var ctx = arg.context, hr = arg.horizontalPixelRatio, vr = arg.verticalPixelRatio;
      var r = Math.max(2, Math.round(2.6 * Math.min(hr, vr))), gap = Math.round(10 * vr);
      for (var i = 0; i < S.dots.length; i++) {
        var d = S.dots[i];
        var x = ts.timeToCoordinate(d.time); if (x == null) continue;
        var y = S.series.priceToCoordinate(d.price); if (y == null) continue;
        var vx = Math.round(x * hr), vy = Math.round((d.dir === 1 ? y + gap : y - gap) * vr);
        ctx.save();
        ctx.fillStyle = (d.dir === 1 ? S.upColor : S.downColor);
        ctx.beginPath(); ctx.arc(vx, vy, r, 0, Math.PI * 2); ctx.fill();
        ctx.restore();
      }
    });
  }
  function detachStDots() {
    if (stDotsPrim && sCandle) { try { sCandle.detachPrimitive(stDotsPrim.prim); } catch (e) {} }
    stDotsPrim = null;
  }

  function clearMain() {
    // 2026-10-26：新指标 key 必须在此列——否则关不掉、切票会残留（频道内 series + 两个图元）
    ["ma", "ma2", "boll", "supertrend", "chanlun"].forEach(function (k) { (mainSeries[k] || []).forEach(function (s) { try { chart.removeSeries(s); } catch (e) {} }); mainSeries[k] = []; });
    detachStDots();
    detachChanPrim();
  }
  // 中枢图元拆卸（零残留）：必须真 detach，不能只置空引用（同上 priceLine 教训）
  function detachChanPrim() {
    if (chanPrim && sCandle) { try { sCandle.detachPrimitive(chanPrim.prim); } catch (e) {} }
    chanPrim = null;
  }
  function addMainLine(color, width, arr, kd) {
    var s = chart.addSeries(LC.LineSeries, lineOptions(color, width), 0);
    setDataLine(s, arr, kd);
    return s;
  }
  // 复用模式下的增量 setData（不新建 series，零拆建 → 不闪）
  function setDataLine(s, arr, kd) {
    // 2026-10-26 修（主人报「同一时间段出现两条线」）：
    //   null 不能 continue 跳过 —— 跳过等于把「前一段末点」直接连到「后一段首点」，
    //   线会横跨整段空缺（实测超级趋势多头线斜穿整个空头段，与原版不符）。
    //   正解：null 位置写**白空格点**（只有 time、无 value），LC 才会真断线。
    var data = [];
    for (var i = 0; i < arr.length; i++) {
      var t = lcTime(kd[i].timestamp);
      if (arr[i] == null) { data.push({ time: t }); continue; }
      data.push({ time: t, value: arr[i] });
    }
    s.setData(data);
  }
  function buildMain(kd, preserve) {
    // preserve（2026-10-12 主人报「左拖翻页闪一下」）：翻页时 series 构成不变，不拆建只 setData
    //   （removeSeries+addSeries 每页重建 → LC 重布局 = 闪）。数量对不上（指标开关变了）→ 回退全拆建。
    if (preserve) {
      var cfgP = DEFAULTS.main, reuse = [];
      if (cfgP.ma.enabled) cfgP.ma.lines.forEach(function (l) { if (l.visible !== false) reuse.push([l.color, smaVals(kd, l.period)]); });
      if (cfgP.ma2.enabled) cfgP.ma2.lines.forEach(function (l) { if (l.visible !== false) reuse.push([l.color, smaVals(kd, l.period)]); });
      if (cfgP.boll.enabled) { var boP = bollCalc(kd, cfgP.boll.period, cfgP.boll.multiplier); reuse.push([cfgP.boll.colors.upper, boP.up], [cfgP.boll.colors.middle, boP.mid], [cfgP.boll.colors.lower, boP.dn]); }
      // 2026-10-26：新指标的 series 也计入数量校验（少算 → 翻页走错分支、画面错乱）
      if (cfgP.supertrend && cfgP.supertrend.enabled) {
        var stP = cachedSupertrend(kd, cfgP.supertrend);
        supertrendSeriesList(stP, kd, (pal || {}).down || "#35c97f", (pal || {}).up || "#ff5b5b", cfgP.supertrend.alpha)
          .forEach(function (it) { reuse.push([it.color, it.arr]); });
      }
      if (cfgP.chanlun && cfgP.chanlun.enabled) {
        var chP = cachedChanlun(kd, cfgP.chanlun);
        if (cfgP.chanlun.showPens !== false) reuse.push([chanPenColor(), chP.penLine]);
        if (cfgP.chanlun.showSegs !== false) reuse.push([chanSegColor(), chP.segLine]);
      }
      var old = (mainSeries.ma || []).concat(mainSeries.ma2 || [], mainSeries.boll || [], mainSeries.supertrend || [], mainSeries.chanlun || []);
      if (old.length === reuse.length) {
        old.forEach(function (s, i) { setDataLine(s, reuse[i][1], kd); });
        // 中枢框/翻转点不是 series，需跟着新窗口刷新
        if (cfgP.chanlun && cfgP.chanlun.enabled) attachChanPrim(kd, cachedChanlun(kd, cfgP.chanlun));
        if (cfgP.supertrend && cfgP.supertrend.enabled) applySupertrendMarkers(kd, cachedSupertrend(kd, cfgP.supertrend));
        return;
      }
    }
    clearMain();
    var cfg = DEFAULTS.main;
    sYellow.applyOptions({ visible: !!(cfg.defaultTrend.enabled && cfg.defaultTrend.lines[0] && cfg.defaultTrend.lines[0].visible !== false) });
    sWhite.applyOptions({ visible: !!(cfg.defaultTrend.enabled && cfg.defaultTrend.lines[1] && cfg.defaultTrend.lines[1].visible !== false) });
    if (cfg.ma.enabled) cfg.ma.lines.forEach(function (l) { if (l.visible !== false) mainSeries.ma.push(addMainLine(l.color, l.width, smaVals(kd, l.period), kd)); });
    if (cfg.ma2.enabled) cfg.ma2.lines.forEach(function (l) { if (l.visible !== false) mainSeries.ma2.push(addMainLine(l.color, l.width, smaVals(kd, l.period), kd)); });
    if (cfg.boll.enabled) {
      var bo = bollCalc(kd, cfg.boll.period, cfg.boll.multiplier);
      mainSeries.boll.push(addMainLine(cfg.boll.colors.upper, cfg.boll.widths.upper, bo.up, kd));
      mainSeries.boll.push(addMainLine(cfg.boll.colors.middle, cfg.boll.widths.middle, bo.mid, kd));
      mainSeries.boll.push(addMainLine(cfg.boll.colors.lower, cfg.boll.widths.lower, bo.dn, kd));
    }
    // 2026-10-28 超级趋势：**两条 series（涨段/跌段），翻转处不断接**。
    //   主人截图定稿：红绿交接允许断开，不要为了“一条线”在翻转点补点（补点会重叠成两条）。
    //   各段只含本方向点，另一侧 null → setDataLine 写空点自然断线。
    if (cfg.supertrend && cfg.supertrend.enabled) {
      var stv = cachedSupertrend(kd, cfg.supertrend);
      var cRise = (pal || {}).down || "#35c97f", cFall = (pal || {}).up || "#ff5b5b";
      // 每段一条 series：涨段绿（价格下方）/ 跌段红（价格上方），段间断开
      supertrendSeriesList(stv, kd, cRise, cFall, cfg.supertrend.alpha).forEach(function (it) {
        mainSeries.supertrend.push(addMainLine(it.color, 1.4, it.arr, kd));
      });
      applySupertrendMarkers(kd, stv);
    }
    // 2026-10-26 缠论：笔/线段折线 + 中枢矩形图元
    if (cfg.chanlun && cfg.chanlun.enabled) {
      var chv = cachedChanlun(kd, cfg.chanlun);
      if (cfg.chanlun.showPens !== false) mainSeries.chanlun.push(addMainLine(chanPenColor(), 1, chv.penLine, kd));
      if (cfg.chanlun.showSegs !== false) mainSeries.chanlun.push(addMainLine(chanSegColor(), 2, chv.segLine, kd));
      attachChanPrim(kd, chv);
    }
  }
  // 超级趋势翻转点挂载（重复调用安全：先 detach 再 attach）
  function applySupertrendMarkers(kd, stv) {
    detachStDots();
    if (!sCandle || !stv || !stv.dots || !stv.dots.length) return;
    var dots = [];
    for (var i = 0; i < stv.dots.length; i++) {
      var d = stv.dots[i], b = kd[d.i];
      if (!b || d.price == null) continue;
      dots.push({ time: lcTime(b.timestamp), price: d.price, dir: d.dir });
    }
    if (!dots.length) return;
    stDotsPrim = makePrimitive(drawStDots);
    stDotsPrim.prim.__kst = 1;   // 标记超级趋势图元（探针识别）
    stDotsPrim.S.dots = dots;
    stDotsPrim.S.upColor = (pal || {}).up || "#ff5b5b";
    stDotsPrim.S.downColor = (pal || {}).down || "#35c97f";
    try { sCandle.attachPrimitive(stDotsPrim.prim); } catch (e) { stDotsPrim = null; }
  }
  // 中枢矩形图元挂载/刷新（重复调用安全：先 detach 再 attach）
  //   2026-11-13 夏天：同一个图元兼画 合并K / 分型 / 买卖点（不再多建图元，避免多份 autoscale 副作用）
  function attachChanPrim(kd, chv) {
    detachChanPrim();
    if (!sCandle || !chv) return;
    var any = (chv.boxes && chv.boxes.length) || (chv.bands && chv.bands.length)
      || (chv.merges && chv.merges.length) || (chv.fractals && chv.fractals.length)
      || (chv.bspSeg && chv.bspSeg.length) || (chv.bspPen && chv.bspPen.length);
    if (!any) return;
    var times = [];
    for (var i = 0; i < kd.length; i++) times.push(lcTime(kd[i].timestamp));
    chanPrim = makePrimitive(drawChanBoxes);
    chanPrim.prim.__kchan = 1;   // 标记缠论图元（探针识别）
    chanPrim.S.boxes = chv.boxes || [];
    chanPrim.S.bands = chv.bands || [];
    chanPrim.S.times = times;
    chanPrim.S.segColor = chanBoxColor();
    chanPrim.S.penColor = (pal || {}).down || "#089981";
    chanPrim.S.bandUp = (pal || {}).up || "#ff5b5b";
    chanPrim.S.bandDown = (pal || {}).down || "#35c97f";
    // 2026-11-13 新增层
    chanPrim.S.merges = chv.merges || [];
    chanPrim.S.fractals = chv.fractals || [];
    chanPrim.S.bspSeg = chv.bspSeg || [];
    chanPrim.S.bspPen = chv.bspPen || [];
    var chc0 = DEFAULTS.main.chanlun || {};
    chanPrim.S.mergeWidth = Math.max(2, Math.min(40, +chc0.mergeWidth || 14));
    chanPrim.S.upColor = (pal || {}).up || "#ff5b5b";
    chanPrim.S.downColor = (pal || {}).down || "#35c97f";
    chanPrim.S.bspBuy = (pal || {}).up || "#ff5b5b";
    chanPrim.S.bspSell = (pal || {}).down || "#35c97f";
    chanPrim.S.tagBg = (pal || {}).tag || "rgba(8,13,26,.92)";
    try { sCandle.attachPrimitive(chanPrim.prim); } catch (e) { chanPrim = null; }
  }

  function clearSubs() {
    _paneSolo = -1;   // 副图重建（切周期/改指标）→ 放大态作废
    subSeries.forEach(function (s) { try { chart.removeSeries(s); } catch (e) {} }); subSeries = [];
    subMarkers.forEach(function (m) { try { m.setMarkers([]); } catch (e) {} }); subMarkers = [];
    subPrims = []; subPanes = 0; _subPaneKeys = null;
    var panes = (typeof chart.panes === "function") ? chart.panes() : [];
    for (var i = panes.length - 1; i >= 1; i--) { try { chart.removePane(i); } catch (e) {} }
  }
  // 副图 pane：缩小上下边距，让 series 撑满窗高（MACD/KDJ/活跃市值等不被压扁）
  function setPaneMargins(pi) {
    try { chart.priceScale("right", pi).applyOptions({ autoScale: true, scaleMargins: { top: 0.02, bottom: 0.02 } }); } catch (e) {}
    // 剥离 markers 图元注入的 autoscale margins（否则副图被撑出空条）
    try { chart.panes()[pi].getSeries().forEach(tightAutoscale); } catch (e) {}
  }
  // 副图窗高度持久化（LC 无窗高事件）：拖完/关闭时记各窗高度比例，重开时按比例还原。
  // 2026-10-11 修（主人报「副图高度每次重启浏览器都变回去」）：
  //   ① 拖拽走 LC 内部 Sn(pointer) 库，仅在分隔条（9px handler）上生效 ⇒ capturePaneHeights 必须在
  //      **document 级**监听 pointerup/mouseup（挂在 #klineChart 上拖拽时事件会被 LC 吞）。
  //   ② LC 建 pane 后布局**异步**（实测设 factor 后 ~200ms 才反映到 height；30ms 时 height 仍为 0）
  //      ⇒ applyPaneHeights 单次调用会被后续布局覆盖 ⇒ 改为多档延时重试。
  //   ③ buildSubs 每次 clearSubs 重建 pane（新 pane = 默认 factor）⇒ 每次重建后都要重施。
  // 2026-10-12 修（主人报「分时/日线拖完分隔条，另一个周期的高度也被改」）：
  //   ④ paneRatios 原为**单一数组**，d/w/t 三周期共用 ⇒ 任一周期 capture 即覆盖其余周期。
  //      改为**按周期隔离**：d/w/t 各一键。
  //   ⑤ 分钟周期接入 → 键域扩，防写穿 d。
  //   ⑥ 二次修订（主人拍板）：**分钟五档共用一个 m 键**（档间切换无需隔离，设置少一半）；
  //      键域 = d/w/t/m。迁移：旧 m1/m5/m15/m30/m60 键 → 取第一个非空作 m。
  var _applyPaneTimers = [];
  // 2026-10-14（主人报「来回切指标①②几次，副图高度就变」）：副图 pane 全拆建的时间戳。
  //   重建后 LC 布局异步（实测 ~400ms 才落定），期间读到的是**分布畸变的中间态**
  //   （主图独占 582px、副窗各 2px）→ 写进存储即持久污染。重建后静默期内 capture 拒写。
  var _paneRebuildAt = 0;
  var PANE_SETTLE_MS = 600;
  // 2026-11-02 主人：双击副图把该窗放大（主图不动），其余副图**压成窄条**；再双击还原。
  //   裁定经过：先试过「其它副图完全消失」（按 _subSoloKey 重建、只留一窗）—— 主人看后
  //   选了压缩方案（“现在这种效果就挺好，其他附图压缩”），因为重建会闪、且窄条还能看出占比。
  //   所以：用 stretchFactor 按像素分配，LC 每窗 30px 硬下限就是收起态高度。
  var _paneSolo = -1;                 // 放大中的 pane 下标（-1 = 无）
  var _paneSoloSaved = null;         // 放大前各窗实测高度（像素）→ 还原用
  var PANE_SOLO_MIN = 30;            // 收起态窗高：LC 每窗硬下限（压不到 0）
  // paneRatios 键域（顺序固定 → 迁移/落盘结构稳定可比对）
  var paneRatioKeys = ["d", "w", "t", "m"];
  function paneKeyCur() {
    if (!cur) return "d";
    if (isMinute(cur.period)) return "m";   // 分钟五档共用（⑥）
    return (PERIOD_KEYS.indexOf(cur.period) >= 0) ? cur.period : "d";
  }
  // 旧值迁移（2026-10-12）：旧结构 = 裸数组（周期共用一份占比）。
  //   口径：旧数组同时赋给 d 与 w（日/周副图构成一致，占比可直接沿用）；
  //        其余键（t 与各分钟档）留空 []（分时固定 2 窗、分钟档窗数与日/周不同，
  //        强套旧占比会错位 → 这些周期用 LC 默认窗高）。
  //   幂等：已是新结构时只补齐/纠正各键类型，不动已有数值；tools 下其他键（chips/adjust/bs/cost）不碰。
  //   兼容链：裸数组 → {d,w,t} → {d,w,t,m1..m60} → {d,w,t,m}（⑥ 分钟五档合并：旧五键取第一个非空作 m）。
  function migratePaneRatios() {
    var t = DEFAULTS.tools && DEFAULTS.tools.paneRatios;
    var next = {};
    paneRatioKeys.forEach(function (k) { next[k] = []; });
    if (t && typeof t === "object" && !Array.isArray(t)) {
      paneRatioKeys.forEach(function (k) { if (Array.isArray(t[k])) next[k] = t[k]; });
      // ⑥ 旧分钟五键 → 第一个非空作 m（共用）
      if (!next.m.length) {
        for (var mi = 0; mi < MINUTE_KEYS.length; mi++) {
          var oldM = t[MINUTE_KEYS[mi]];
          if (Array.isArray(oldM) && oldM.length) { next.m = oldM.slice(); break; }
        }
      }
    } else if (Array.isArray(t)) {
      var old = t.filter(function (x) { return typeof x === "number" && isFinite(x); });
      next.d = old.slice(); next.w = old.slice();
    }
    DEFAULTS.tools.paneRatios = next;
    return next;
  }
  // 读口：只取当前周期键（结构异常时先迁移），保证调用方永远拿到数组。
  function paneRatiosCur() {
    var t = DEFAULTS.tools.paneRatios;
    if (!t || typeof t !== "object" || Array.isArray(t)) t = migratePaneRatios();
    var k = paneKeyCur();
    if (!Array.isArray(t[k])) t[k] = [];
    return t[k];
  }
  // 写口：按**指定键**写入（按周期隔离——绝不触碰其他周期已存占比）。
  //   2026-10-14：capture 改为延迟采样，采样期间用户可能切周期 ⇒ 键在调度期快照后传入，
  //   不能等到回调里再取 paneKeyCur()（会把 A 周期的窗高写进 B 周期键）。
  //   ⇒ 键必须在调度期快照，不能等到回调里再取 paneKeyCur()。
  function paneRatiosSetFor(key, arr) {
    var t = DEFAULTS.tools.paneRatios;
    if (!t || typeof t !== "object" || Array.isArray(t)) t = migratePaneRatios();
    if (paneRatioKeys.indexOf(key) < 0) return;
    t[key] = arr;
  }
  // 判定 clientY 是否落在某条 pane 分隔条附近（±8px）：只有「拖分隔条」才算改窗高。
  //   2026-10-14：原判据是「pointerdown 在 #klineChart 内」，把图表区任意点击也算进来
  //   ——用户在重建后随手点一下图表就会触发 capture，撞上在途布局写出垃圾比例。
  function nearPaneSeparator(clientY) {
    if (!chart) return false;
    try {
      var box = $("klineChart"); if (!box) return false;
      var y = clientY - box.getBoundingClientRect().top;
      var acc = 0, panes = chart.panes();
      for (var i = 0; i < panes.length - 1; i++) {
        acc += (panes[i].getHeight ? +panes[i].getHeight() : 0) || 0;
        if (Math.abs(y - acc) <= 8) return true;
      }
    } catch (e) {}
    return false;
  }
  // 当前各 pane 高度（布局未就绪/异常时返回 null）
  function paneHeightsNow() {
    if (!chart) return null;
    try {
      var hs = chart.panes().map(function (p) { return (p.getHeight ? +p.getHeight() : 0) || 0; });
      if (!hs.length || hs.some(function (x) { return !(x > 0); })) return null;
      return hs;
    } catch (e) { return null; }
  }
  // 鼠标 y 落在哪个 pane（-1 = 不在窗内）；用于双击命中判定
  function paneIndexAt(clientY) {
    if (!chart) return -1;
    try {
      var box = $("klineChart"); if (!box) return -1;
      var y = clientY - box.getBoundingClientRect().top;
      var panes = chart.panes(), acc = 0;
      for (var i = 0; i < panes.length; i++) {
        var h = (panes[i].getHeight ? +panes[i].getHeight() : 0) || 0;
        if (h > 0 && y >= acc && y < acc + h) return i;
        acc += h;
      }
    } catch (e) {}
    return -1;
  }
  // 双击副图：主图高度**锁死不变**，目标副图吃掉其余副图让出的高度，其余副图压到 LC 下限（≈30px，相当于收起）。
  //   ✖ 不用 `IPaneApi.setHeight()`：实测它只被布局当成一次性的 factor 换算，随后被同步重排冲掉
  //     （实测设 [493,269,1,1,1] 得到 [503,117,122,80,30]）。stretchFactor 是 LC 唯一稳定的窗高通道，
  //     且每窗有 30px 硬下限，所以「完全隐藏」做不到，收起后余一条窄带。
  function togglePaneSolo(pi) {
    if (!chart || pi <= 0) return false;
    var panes = chart.panes();
    if (!panes.length || pi >= panes.length) return false;
    // 收起态只隐窗内 series（✖ 连价格轴一起隐会触发 LC 重排、把 factor 归一）
    var setSubVisible = function (idx, on) {
      try {
        (panes[idx].getSeries() || []).forEach(function (s) { try { s.applyOptions({ visible: !!on }); } catch (e) {} });
      } catch (e) {}
    };
    // 还原：回写双击前实测窗高（比读 paneRatios 更准，也不受存储有无影响）
    if (_paneSolo === pi) {
      var saved = _paneSoloSaved; _paneSolo = -1; _paneSoloSaved = null;
      for (var j = 1; j < panes.length; j++) setSubVisible(j, true);
      if (saved && saved.length === panes.length) {
        for (var i = 0; i < panes.length; i++) { try { panes[i].setStretchFactor(Math.max(1, saved[i])); } catch (e) {} }
      } else { try { scheduleApplyPaneHeights(); } catch (e) {} }
      return true;
    }
    var hs = paneHeightsNow();
    if (!hs || hs.length !== panes.length) return false;
    var total = hs.reduce(function (a, b) { return a + b; }, 0);
    var mainH = hs[0];                                     // 主图不动
    var others = Math.max(0, panes.length - 2);            // 除主图与目标窗外的副图数
    var targetH = total - mainH - PANE_SOLO_MIN * others;
    if (!(targetH > PANE_SOLO_MIN)) targetH = PANE_SOLO_MIN;
    _paneSoloSaved = hs.slice();
    _paneSolo = pi;
    for (var k = 0; k < panes.length; k++) {
      var f = (k === 0) ? mainH : (k === pi ? targetH : PANE_SOLO_MIN);
      try { panes[k].setStretchFactor(f); } catch (e) {}
      if (k > 0 && k !== pi) setSubVisible(k, false);
    }
    return true;
  }
  function capturePaneHeights(prevH) {
    if (!chart) return;
    if (_paneSolo >= 0) return;   // 双击放大的临时窗高不落盘（还原后仍用主人拖过的占比）
    // 2026-10-14 护栏①（主人报「来回切指标①②几次，副图高度就变」）：副图 pane 刚全拆建
    //   （切模板 / 改副图开关 / 改排序）时 LC 布局在途，此刻读到的是分布畸变的中间态
    //   → 写进存储即持久污染（切模板几次后高度就再也回不去）。重建后静默期内拒写。
    if (Date.now() - _paneRebuildAt < PANE_SETTLE_MS) return;
    // 仅弹窗可见时记录（document 级监听会在页面任意 pointerup 触发，避免无关点击写值）
    try {
      var m = $("klineModal");
      if (m && m.style.display === "none") return;
    } catch (e) {}
    var key = paneKeyCur();   // 调度期快照：延迟采样期间切了周期也不写错键
    var h1;
    try { h1 = chart.panes().map(function (p) { return (p.getHeight ? +p.getHeight() : 0) || 0; }); }
    catch (e) { return; }
    // 高度未就绪（全 0）或**部分窗为 0**（LC 重布局途中，实测 [69.6,0,0,0]）→ 不写。
    //   稳态下 LC 每窗钳制最小 30px，不会出现 0。
    if (!h1.length || h1.some(function (x) { return !(x > 0); })) return;
    // 2026-10-14 护栏②：拖拽前后高度无变化 → 用户只是「点了一下」没改窗高，不写。
    //   （裸点分隔条 / 拖拽被 LC 内部重置后回到原值，都属此列。）
    if (prevH && prevH.length === h1.length) {
      var moved = false;
      for (var pi2 = 0; pi2 < h1.length; pi2++) { if (Math.abs(h1[pi2] - prevH[pi2]) > 1) { moved = true; break; } }
      if (!moved) return;
    }
    // 2026-10-14 护栏③：二次采样——布局稳定才写。LC 重布局途中还会出现**分布畸变但无 0 值**
    //   的中间态（实测 [582.4,2,2,3.2]，其 sum 与稳态相同，故 sum 校验拦不住）；隔 120ms 复采，
    //   两样本逐窗一致（±1px）才认定为稳态。
    setTimeout(function () {
      if (!chart) return;
      try {
        var h2 = chart.panes().map(function (p) { return (p.getHeight ? +p.getHeight() : 0) || 0; });
        if (h2.length !== h1.length) return;
        for (var i = 0; i < h2.length; i++) { if (!(h2[i] > 0) || Math.abs(h2[i] - h1[i]) > 1) return; }
        var sum = h2.reduce(function (a, b) { return a + b; }, 0);
        if (!(sum > 0)) return;
        // 2026-10-12 护栏④（主人报「切一次周期高度就回默认」）：存值长度 ≠ 当前 pane 数且差得
        //   离谱（±1 内允许——副图数据可用性会造成 ±1 窗漂移，见 applyPaneHeights 前缀对齐）→ 不写。
        var saved = DEFAULTS.tools.paneRatios && DEFAULTS.tools.paneRatios[key];
        if (Array.isArray(saved) && saved.length && Math.abs(saved.length - h2.length) > 1) return;
        // 只写该周期键（按周期隔离）：拖日线分隔条不会动到 w/t/分钟档已存占比
        paneRatiosSetFor(key, h2.map(function (x) { return +(x / sum).toFixed(6); }));
        saveSettings();   // 采样已落定 → 立刻落盘（_capOnUp 里的 saveSettings 早于本次写入）
      } catch (e) {}
    }, 120);
  }
  // 按高度比例还原各 pane 高度。
  //   paneRatios 为**高度占比**（capture 侧写入）；此处换算成 stretchFactor = 占比（LC 按 factor 比例分配）。
  //   按周期隔离（2026-10-12）：只读 cur.period 对应键（分钟档已同步扩键）；该周期无存值
  //   （如迁移后首次用 t 或某分钟档）→ 直接返回，用 LC 默认窗高。
  //   兼容旧值：若存储为旧版 factor 数组（和为 pane 数），先归一化为占比。
  function applyPaneHeights() {
    if (!chart) return;
    var r = paneRatiosCur();
    if (!r || !r.length) return;
    try {
      var panes = chart.panes();
      if (!panes.length) return;
      // 2026-10-12 修（主人报「周线副图高度也无法保存」）：窗数不匹配从「拒施」改为**前缀对齐**
      //   ——窗数会因副图数据可用性漂移（实测：周线 amv 全空 → amv 副图被 subOn 数据守卫跳过，
      //   周线比日线少一窗；同周期内窗口数也可能变），拒施 = 已存占比永久失效 = 永远默认高度。
      //   对齐口径：占比按**当前实际窗数**重整——多则截断、少则把末窗补平（均归一化），
      //   拖过的主窗/副窗相对关系尽量保留（前缀对齐），不因窗数漂移整份丢弃。
      var sum = r.reduce(function (a, b) { return a + (b > 0 ? b : 0); }, 0);
      if (!(sum > 0)) return;
      var norm = r.map(function (x) { return (x > 0 ? x : 0) / sum; });
      if (norm.length !== panes.length) {
        if (norm.length > panes.length) norm = norm.slice(0, panes.length);
        else { while (norm.length < panes.length) norm.push(norm[norm.length - 1] || 1 / panes.length); }
      }
      var s2 = norm.reduce(function (a, b) { return a + b; }, 0);
      if (!(s2 > 0)) return;
      norm = norm.map(function (x) { return x / s2; });
      for (var i = 0; i < panes.length; i++) { try { panes[i].setStretchFactor(norm[i]); } catch (e) {} }
    } catch (e) {}
  }
  // 多档重试（LC 布局异步）：清旧定时器，在多个时点重施（幂等）。
  function scheduleApplyPaneHeights() {
    _applyPaneTimers.forEach(function (t) { try { clearTimeout(t); } catch (e) {} });
    _applyPaneTimers = [0, 30, 120, 300].map(function (d) {
      return setTimeout(function () { applyPaneHeights(); }, d);
    });
  }
  function addSubLine(pi, arr, kd, color, extra) {
    var s = chart.addSeries(LC.LineSeries, lineOptions(color, 1, Object.assign({ priceScaleId: "right" }, extra || {})), pi);
    var data = [];
    for (var i = 0; i < arr.length; i++) { if (arr[i] == null) continue; data.push({ time: lcTime(kd[i].timestamp), value: arr[i] }); }
    s.setData(data); subSeries.push(s); return s;
  }
  // 副图数据计划（2026-10-12 左拖不闪重构）：把「副图构成」与「建/更新」分离——
  //   plan = 各窗的 series/markers/prim 数据规格；buildSubs 按计划新建或（preserve）原地更新。
  //   动机：翻页只是头部追加历史根，series/pane 构成不变，全拆重建（clearSubs removePane）
  //   会让 LC 重布局 → 视觉闪一下。计划式让「同一构成」走零拆建路径；构成变了自动回退全拆。
  /* 虚拟成交量（2026-11-05 主人：K 线盘中都显示）
     · 口径：按已交易分钟外推 —— 预估全天额 = 当前累计额 ÷ 已过分钟 × 240。
       A 股连续竞价 240 分钟（09:30–11:30 / 13:00–15:00），午休 11:30–13:00 不计。
     · 只对**日线最后一根且就是今天**生效；盘前 / 15:00 后 / 非今日 bar 一律不画。
     · 不用节假日表：休市日没有今日 bar，条件天然不命中。 */
  function tradedMinutesOf(now) {
    var d = new Date(now == null ? Date.now() : now);
    var wd = d.getDay();
    if (wd === 0 || wd === 6) return null;
    var m = d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
    if (m < 570 || m >= 900) return null;          // 09:30 前 / 15:00 后
    if (m <= 690) return m - 570;                  // 上午段
    if (m < 780) return 120;                       // 午休：上午已走完
    return 120 + (m - 780);                        // 下午段
  }
  function virtualVolPct(now) {
    var tm = tradedMinutesOf(now);
    if (tm == null) return null;
    var p = tm / 240;
    return (p >= 1 / 48 && p < 1) ? p : null;      // 开盘头 5 分钟不出（外推会爆表），收盘后不出
  }
  function todayT8(now) {
    var d = new Date(now == null ? Date.now() : now);
    var z = function (n) { return (n < 10 ? "0" : "") + n; };
    return "" + d.getFullYear() + z(d.getMonth() + 1) + z(d.getDate());
  }
  function hhmmNow(now) {
    var d = new Date(now == null ? Date.now() : now);
    var z = function (n) { return (n < 10 ? "0" : "") + n; };
    return z(d.getHours()) + z(d.getMinutes());
  }
  function hhmm4(s) { var d = String(s == null ? "" : s).replace(/\D/g, ""); return d.length >= 4 ? d.slice(0, 4) : ""; }

  /* 虚拟成交量 · 成交进度权重（2026-11-05 主人：一天的量不是线性的）

     【为什么不能线性】A 股日内成交是 U 型：开盘半小时与尾盘各占大头，午间最淡。
       线性（VOL×240/FROMOPEN，通达信原公式）在早盘会**低估**全天量、午后又**高估**。

     【做法】预估全天额 = 当前累计额 ÷ 已走时段的历史成交占比。占比按优先级取：
       ① 该股**上一交易日**的逐分钟成交分布（同券同刻，最贴个股自己）；
       ② 拿不到（新股/停牌/接口失败）→ 标准 U 型分段表（早盘 18% / 上午 27% /
          下午 28% / 尾盘 27%）；
       ③ 再不行 → 退回线性时间进度（只在 ① 未就绪的第一帧）。
       ①是异步拉取的（/api/intraday?date=上一交易日），到货后自动重绘副图一次。 */
  var U_SEG = [[30, 0.18], [90, 0.27], [90, 0.28], [30, 0.27]];   // [分钟数, 占比]
  function uShapeProgress(hhmm) {
    var v = Number(hhmm);
    if (!(v >= 930)) return null;
    var t = Math.floor(v / 100) * 60 + (v % 100);
    var m;
    if (t <= 690) m = t - 570;                     // 09:30–11:30
    else if (t < 780) m = 120;                     // 午休：上午已走完
    else m = 120 + (t - 780);                      // 13:00–15:00
    if (m < 0) return null;
    if (m > 240) m = 240;
    var acc = 0, left = m;
    for (var i = 0; i < U_SEG.length && left > 0; i++) {
      var use = Math.min(left, U_SEG[i][0]);
      acc += U_SEG[i][1] * use / U_SEG[i][0];
      left -= use;
    }
    return acc;
  }

  var _profCache = {};        // code|dates → { slots:[HHMM], cum:[0..1] }
  var _profPending = {};
  function profKey(code, d8) { return String(code || "").toUpperCase() + "|" + d8; }
  function buildProfile(p) {
    var pts = (p && p.points) || [];
    var slots = (p && p.session && p.session.slots) || [];
    if (!pts.length || !slots.length) return null;
    var by = {};
    pts.forEach(function (x) {
      var t = hhmm4(x && x.t);
      if (!t) return;
      by[t] = (by[t] || 0) + (Number(x.volume) || 0);
    });
    var tot = 0, cum = [], sl = [];
    slots.forEach(function (s, i) {
      var t = hhmm4(s);
      if (!t) return;
      sl.push(t);
      tot += by[t] || 0;
      cum.push(tot);
    });
    if (!(tot > 0) || !cum.length) return null;
    return { slots: sl, cum: cum.map(function (x) { return x / tot; }) };
  }
  // 多日合并：逐槽位取**累计占比的均值**（同权重，防某一天异动主导）
  function mergeProfiles(list) {
    if (!list || !list.length) return null;
    var slots = list[0].slots, n = slots.length, cum = [];
    for (var i = 0; i < n; i++) {
      var s = 0, c = 0;
      list.forEach(function (p) { if (p.cum[i] != null) { s += p.cum[i]; c++; } });
      cum.push(c ? s / c : null);
    }
    return { slots: slots, cum: cum };
  }
  function progressOf(prof, hhmm) {
    if (!prof || !prof.slots) return null;
    var v = Number(hhmm), last = -1;
    for (var i = 0; i < prof.slots.length; i++) {
      if (Number(prof.slots[i]) <= v) last = i; else break;
    }
    return (last >= 0 && prof.cum[last] != null) ? prof.cum[last] : null;
  }

  /* 拉前 N 个交易日的分时（只为算权重，不画）。
     **不阻塞图**：首帧一律用 U 型兑底，请求全回后才重绘一次（renderDaily preserve，不闪）。
     并发本身有节制（同券最多 3 个请求，命中服务端 60s 缓存时单个 ~25-35ms）。 */
  var PROF_DAYS = 3;          // 取前 3 个交易日（单日遇异动日会偏，3 日均值平滑）
  function ensureProfile(code, dates) {
    if (!dates || !dates.length) return;
    var k = profKey(code, dates.join("-"));
    if (_profCache[k] || _profPending[k]) return;
    _profPending[k] = true;
    var left = dates.length, profs = [];
    var finish = function () {
      if (--left > 0) return;
      _profPending[k] = false;
      var prof = mergeProfiles(profs);
      if (!prof) return;
      _profCache[k] = prof;
      if (cur && cur.period === "d" && lastKd && lastKd.length) {
        try { renderDaily(lastKd, true); } catch (e) { /* 重绘失败不影响已有图 */ }
      }
    };
    dates.forEach(function (d8) {
      fetch("/api/intraday/" + encodeURIComponent(code) + "?date=" + d8)
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (p) { var x = buildProfile(p); if (x) profs.push(x); })
        .catch(function () { /* 单日失败：用其余日子 */ })
        .then(finish);
    });
  }
  function virtOf(kd) {                            // → { idx, p } 或 null
    if (!cur || cur.period !== "d") return null;
    if (!kd || !kd.length) return null;
    var last = kd[kd.length - 1];
    if (!last || last.t8 !== todayT8()) return null;
    if (virtualVolPct() == null) return null;      // 时段闸（含头 5 分钟）
    var now4 = hhmmNow();
    var hist = kd.slice(0, -1).slice(-PROF_DAYS).map(function (b) { return b.t8; });
    var prog = null;
    if (hist.length) {
      var prof = _profCache[profKey(cur.code, hist.join("-"))] || null;
      if (prof) prog = progressOf(prof, now4);
      else ensureProfile(cur.code, hist);
    }
    if (!(prog > 0.02) || prog >= 0.999) prog = uShapeProgress(now4);
    if (!(prog > 0.02) || prog >= 0.999) prog = virtualVolPct();
    if (!(prog > 0.02) || prog >= 0.999) return null;
    return { idx: kd.length - 1, p: prog };
  }
  function buildSubsPlan(kd, ind, rsi) {
    var panes = [];
    var pi = 1;
    reconcileSubOrder();
    DEFAULTS.sub.paneOrder.forEach(function (key) {
      if (!subOn(key, kd)) return;
      var ops = [];
      if (key === "amount") {
        // 2026-11-02 主人：照通达信「成交量分析副图」公式重做柱形（涨跌停/假阴阳/普通阴阳/平盘/半量/倍量/倍倍量）。
        //   hist 保留全量数值只用于撑纵轴，颜色全透明；实际柱体一律由 drawAmountBars 画，
        //   避免 hist 色与图元色两套来源打架。
        ops.push({ op: "hist", data: kd.map(function (b) { return { time: lcTime(b.timestamp), value: b.amount == null ? 0 : b.amount, color: "rgba(0,0,0,0)" }; }) });
        ops.push({ op: "line", arr: ind.amountMA10 });
        ops.push({ op: "line", arr: ind.amountMA20 });
        ops.push({ op: "prim", fn: drawAmountBars, S: { code: cur.code, bars: kd.map(function (b) { return { time: lcTime(b.timestamp), open: b.open, close: b.close, amount: b.amount }; }), virt: virtOf(kd) } });
      } else if (key === "amv") {
        var ac = DEFAULTS.sub.amvC || {};
        // 2026-11-02 主人：活跃市值按均线排列染色——多头红 / 空头绿 / 夹在 ma10 与白线之间为红绿渐变。
        //   线本身由 drawAmvColor 逐段画色；这里留一条**透明线**只为撑纵轴与图例取值。
        ops.push({ op: "line", arr: kd.map(function (b) { return b.amv; }), color: "rgba(0,0,0,0)", extra: { lineWidth: 2 } });
        ops.push({ op: "line", arr: kd.map(function (b) { return b.amvMa; }), color: ac.ma || "#ffd166", extra: { lineStyle: LC.LineStyle.Dashed } });
        ops.push({ op: "line", arr: kd.map(function (b) { return b.amvWhite; }), color: ac.white || pal.white });
        ops.push({ op: "prim", fn: drawAmvColor, S: {
          times: kd.map(function (b) { return lcTime(b.timestamp); }),
          amv: kd.map(function (b) { return b.amv; }),
          ma10: kd.map(function (b) { return b.amvMa; }),
          white: kd.map(function (b) { return b.amvWhite; }),
          cUp: pal.up, cDown: pal.down
        } });
        // 分位：隐藏曲线 + 曲线下方填色（越高越红、越低越绿；平滑 3 期）
        ops.push({ op: "prim", fn: drawAmvPctArea, S: {
          pct: amvPctSmooth(amvPctCalc(kd), 3),
          amv: kd.map(function (b) { return b.amv; }),
          cUp: pal.up, cDown: pal.down
        } });
      } else if (key === "mf") {
        // 主力动向（2026-10-16）：资金柱（主力资金，正=红/负=绿）+ 主买细柱（橙，公式：主动买入*0.7*0.0001）+ 双占比/Q 数值（入图例）
        // 配色守本仓「红涨绿跌」语义 token（2026-10-16 主人拍板）：主力资金柱 pal.up(--up 红) / pal.down(--down 绿)；
        //   主买细柱与图例「主买」= pal.mfYellow(--mf-yellow 亮黄)；图例 占成交/占流通/Q = pal.mfOrange（数值非图元）。不硬编码 hex。
        var mfAny = kd.some(function (b) { return b.mfMain != null || b.mfZc != null; });
        ops.push({ op: "hist", data: kd.map(function (b) {
          var v = b.mfMain; return { time: lcTime(b.timestamp), value: v == null ? 0 : v,
            // 2026-10-30 主人：柱体 70%（与成交额阴线柱同口径）
            color: v == null ? "rgba(0,0,0,0)" : hexToRgba(v >= 0 ? pal.up : pal.down, SUB_BAR_ALPHA) };
        }) });
        ops.push({ op: "prim", fn: drawMfThin, S: {
          times: kd.map(function (b) { return lcTime(b.timestamp); }),
          vals: kd.map(function (b) { return b.mfBuy == null ? null : b.mfBuy * 0.7; }),
          color: pal.mfYellow } });   // 主买细柱：亮黄（与红柱对比强；2026-10-16 主人拍板）
        // 无 L2 覆盖：留下 pane 并注明「不可用」（主人 2026-10-16：不让人以为指标不存在）
        ops.push({ op: "prim", fn: drawMfNote, S: { text: mfAny ? "" : "主力动向：该股无 L2 数据（不可用）" } });
      } else if (key === "kdj") {
        ops.push({ op: "line", arr: ind.kdjJ, color: "#D81B60", extra: { lineWidth: 2, priceFormat: { type: "custom", formatter: function (v) { return v.toFixed(0); } } }, priceLines: [85, 30, 13] });
        ops.push({ op: "line", arr: ind.stochShort, color: "#00BCD4" });
        ops.push({ op: "line", arr: ind.stochLong, color: "#F9A825" });
        ops.push({ op: "markers", markers: kdjMarkers(kd.map(function (b) { return { time: lcTime(b.timestamp) }; }), ind.stochShort, ind.stochLong) });
      } else if (key === "brick") {
        ops.push({ op: "candle", data: kd.map(function (b, i) { var v = ind.brick[i]; var p = i > 0 ? ind.brick[i - 1] : v; var pv = p == null ? v : p; return { time: lcTime(b.timestamp), open: pv, high: Math.max(pv, v), low: Math.min(pv, v), close: v }; }) });
        ops.push({ op: "markers", markers: brickMarkers(kd.map(function (b) { return { time: lcTime(b.timestamp) }; }), ind.brick) });
      } else if (key === "macd") {
        // 柱值 ×2（tckx/通达信口径）；series 数据必须同用 ×2，否则 autoscale 按 ×1 算 → 柱顶被 pane 裁掉
        var macdBar = ind.macdHist.map(function (v) { return v == null ? null : v * 2; });
        ops.push({ op: "hist", data: kd.map(function (b, i) { return { time: lcTime(b.timestamp), value: macdBar[i] == null ? 0 : macdBar[i], color: "rgba(0,0,0,0)" }; }) });
        ops.push({ op: "prim", fn: drawMacdHist, S: { times: kd.map(function (b) { return lcTime(b.timestamp); }), hist: macdBar, dif: ind.macdDif } });
        ops.push({ op: "line", arr: ind.macdDif, color: "#4FC3F7" });
        ops.push({ op: "line", arr: ind.macdDea, color: "#F9A825" });
        ops.push({ op: "markers", markers: macdMarkers(kd.map(function (b) { return { time: lcTime(b.timestamp) }; }), ind.macdDif) });
      } else if (key === "rsi") {
        (DEFAULTS.sub.rsi.lines || []).forEach(function (l, idx) { ops.push({ op: "line", arr: (rsi[idx] || []), color: l.color }); });
      }
      panes.push({ key: key, pi: pi, ops: ops });
      pi++;
    });
    return panes;
  }
  // 副图（日/周：paneOrder 驱动）；分时走 buildSubsIntraday。
  //   preserve=true（翻页）：series/pane 构成不变 → 零拆建，逐 series setData + 图元原地更新。
  //   构成对不上（开关变化/首绘）→ 自动回退全拆建，正确性兑底。
  function buildSubs(kd, ind, rsi, preserve) {
    // 2026-10-19：空数据（如板块周线源不可用）→ 必须**拆掉旧副图**，
    //   否则上一周期的量柱/指标 series 会留在 pane 里，看着像「周线还在画」。
    if (!chart || !kd || !kd.length) { try { clearSubs(); } catch (e) {} return; }
    var off = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    var plan = buildSubsPlan(kd, ind, rsi);
    var flat = [];   // series 类 ops（line/hist/candle），顺序 = 创建顺序
    plan.forEach(function (p) { p.ops.forEach(function (op) { if (op.op === "line" || op.op === "hist" || op.op === "candle") flat.push(op); }); });
    var primOps = []; plan.forEach(function (p) { p.ops.forEach(function (op) { if (op.op === "prim") primOps.push(op); }); });
    var markOps = []; plan.forEach(function (p) { p.ops.forEach(function (op) { if (op.op === "markers") markOps.push(op); }); });
    var paneKeys = plan.map(function (p) { return p.key; });
    var canPreserve = preserve && subSeries.length === flat.length && subPanes === plan.length
      && subPrims.length === primOps.length && _subPaneKeys && _subPaneKeys.join() === paneKeys.join();
    if (canPreserve) {
      // 零拆建路径：逐 series setData（全量替换，LC 不重布局 → 不闪）
      flat.forEach(function (op, i) {
        var s = subSeries[i];
        if (op.op === "line") setDataLine(s, op.arr, kd);
        else s.setData(op.data);
      });
      // 图元原地更新（S 字段 + requestUpdate；不 detach/attach）
      primOps.forEach(function (op, i) {
        var pr = subPrims[i];
        Object.keys(op.S).forEach(function (k2) { pr.S[k2] = op.S[k2]; });
        try { if (pr.S.requestUpdate) pr.S.requestUpdate(); } catch (e) {}
      });
      // markers：按创建顺序复用既有 API（plan 顺序稳定 → 一一对应；空 markers 也 set 空数组）
      var mk = 0;
      markOps.forEach(function (op) {
        if (mk >= subMarkers.length) return;
        try { subMarkers[mk].setMarkers(op.markers); } catch (e) {}
        mk++;
      });
      lastLegend = legendRows(kd, ind, rsi);
      return;
    }
    // 全拆建路径（首绘/构成变化）
    clearSubs();
    _subPaneKeys = paneKeys;
    var seriesIdx = 0;
    plan.forEach(function (p) {
      // 2026-10-16 修（主人报「MACD 的『空』字跑到成交额副图」）：
      //   markers 落 pane **只能按本 pane 定位**。旧实现用 `op.host` 作 **全局扁平下标**
      //   （host:2 → subSeries[2] = 成交额 pane 的 line），与作者本意（pane 内下标）不符 ⇒
      //   多/空标注画到相邻格；开关指标/拖动排序会改变扁平下标 ⇒ 落点还会漂。
      //   现改为「该 pane 的首个 series」（由 pane.key 决定，与 paneOrder/reconcileSubOrder 同源）。
      var paneFirst = null;
      p.ops.forEach(function (op) {
        if (op.op === "line") {
          var s = chart.addSeries(LC.LineSeries, lineOptions(op.color, 1, Object.assign({ priceScaleId: "right" }, op.extra || {})), p.pi);
          setDataLine(s, op.arr, kd);
          subSeries.push(s); if (!paneFirst) paneFirst = s;
          if (op.priceLines) op.priceLines.forEach(function (lv) { try { s.createPriceLine({ price: lv, color: pal.dim, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: false, title: "" }); } catch (e) {} });
        } else if (op.op === "hist") {
          var fmtAmount = (p.key === "amount");
          var hs = chart.addSeries(LC.HistogramSeries, Object.assign({ priceScaleId: "right", base: 0 }, off, fmtAmount ? { priceFormat: { type: "custom", formatter: function (v) { return v >= 1e8 ? (v / 1e8).toFixed(2) + "亿" : v >= 1e4 ? (v / 1e4).toFixed(0) + "万" : v.toFixed(0); } } } : {}), p.pi);
          hs.setData(op.data); subSeries.push(hs); if (!paneFirst) paneFirst = hs;
        } else if (op.op === "candle") {
          var bs = chart.addSeries(LC.CandlestickSeries, { upColor: pal.up, downColor: pal.down, borderUpColor: pal.up, borderDownColor: pal.down, wickUpColor: pal.up, wickDownColor: pal.down, lastValueVisible: false, priceLineVisible: false }, p.pi);
          bs.setData(op.data); subSeries.push(bs); if (!paneFirst) paneFirst = bs;
        } else if (op.op === "prim") {
          var pr = makePrimitive(op.fn);
          Object.keys(op.S).forEach(function (k2) { pr.S[k2] = op.S[k2]; });
          try { subSeries[seriesIdx - 1] && subSeries[seriesIdx - 1].attachPrimitive(pr.prim); } catch (e) {}
          subPrims.push(pr);
        } else if (op.op === "markers") {
          // 恒 push（空也占位）——保 preserve 路径 subMarkers 与 plan 顺序一一对应
          var api = null;
          try { if (paneFirst && LC.createSeriesMarkers) api = LC.createSeriesMarkers(paneFirst, op.markers || []); } catch (e) { api = null; }
          subMarkers.push(api || { setMarkers: function () {} });
        }
        if (op.op !== "markers" && op.op !== "prim") seriesIdx++;
      });
      setPaneMargins(p.pi);
    });
    subPanes = plan.length;
    // 2026-10-14 修（主人报「来回切指标①②几次，副图高度就变」）：全拆建 = 副图 pane 全部重建，
    //   新 pane 的 stretchFactor 回落默认 1，而主图 pane0 从不重建、仍持旧 factor ⇒ 占比从
    //   [0.118,0.294,0.294,0.294] 被拉平成 [0.118,1,1,1]（主图被压到 22px、副图撑高）。
    //   原实现只在 renderDaily 的 !preserve 分支重施窗高，**切模板 / 副图开关 / 排序走 buildSubs
    //   全拆建却没有重施** → 每切一次就漂一次。
    //   口径统一到「构成变化即重施」：凡走全拆建路径都在此重施该周期已存窗高比例；
    //   preserve（翻页零拆建）路径不重施（重施会闪，见 renderDaily 注释）。
    _paneRebuildAt = Date.now();
    scheduleApplyPaneHeights();
    lastLegend = legendRows(kd, ind, rsi);
  }
  // 分时副图：成交量 + MACD + KDJ（2026-10-12 主人需求）；
  //   **指标只从连续竞价起算**（主人指正：竞价段是虚拟撮合，量=0/价为模拟值，
  //   喂指标算出全是垃圾——通达信副图指标只从 09:30 起算）。
  //   kd = 全量（含竞价段，用于量柱/竞价段灰量）；contKd/contInd = 连续段及其指标——
  //   MACD/KDJ series 的 time 用连续段戳，竞价段时间位自然留空（LC 相邻点间空档）。
  function buildSubsIntraday(kd, contKd, ind) {
    if (!chart || !kd || !kd.length) return;
    clearSubs();
    var off = { priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    var vol = chart.addSeries(LC.HistogramSeries, Object.assign({ priceScaleId: "right", priceFormat: { type: "volume" }, base: 0 }, off), 1);
    vol.setData(kd.map(function (b) { return { time: lcTime(b.timestamp), value: b.volume || 0, color: b.auction ? pal.dim : (b.close >= b.open ? pal.up : pal.down) }; }));
    subSeries.push(vol);
    // 未匹配量柱（2026-10-12 主人要求补齐竞价要素，对齐通达信竞价图）：竞价段独有，
    //   **负值**向下伸（与匹配柱同 pane 同刻度分离），红=买方强（un_dir=+1）/绿=卖方强（-1）。
    //   连续竞价段无此数据 → 不画（不编造）；QMT tick 路径无 unmatched → 整列空不建 series。
    var hasUm = kd.some(function (b) { return b.unmatched != null && b.unmatched > 0; });
    if (hasUm) {
      var volUm = chart.addSeries(LC.HistogramSeries, Object.assign({ priceScaleId: "right", priceFormat: { type: "volume" }, base: 0 }, off), 1);
      volUm.setData(kd.map(function (b) {
        if (b.unmatched == null || !(b.unmatched > 0)) return null;
        return { time: lcTime(b.timestamp), value: -b.unmatched, color: (b.unDir >= 0) ? pal.up : pal.down };
      }).filter(Boolean));
      subSeries.push(volUm);
    }
    // MACD/KDJ：只对连续段（time 用连续段戳，竞价段无点）
    var macdBar = ind.macdHist.map(function (v) { return v == null ? null : v * 2; });
    var mh = chart.addSeries(LC.HistogramSeries, Object.assign({ priceScaleId: "right", base: 0 }, off), 2);
    mh.setData(contKd.map(function (b, i) { return { time: lcTime(b.timestamp), value: macdBar[i] == null ? 0 : macdBar[i], color: "rgba(0,0,0,0)" }; }));
    subSeries.push(mh);
    var mhp = makePrimitive(drawMacdHist);
    mhp.S.times = contKd.map(function (b) { return lcTime(b.timestamp); });
    mhp.S.hist = macdBar;
    mhp.S.dif = ind.macdDif;
    try { mh.attachPrimitive(mhp.prim); } catch (e) {}
    subPrims.push(mhp);
    var difS = addSubLine(2, ind.macdDif, contKd, "#4FC3F7");
    addSubLine(2, ind.macdDea, contKd, "#F9A825");
    // KDJ 第三副图：同只连续段
    var sJ = addSubLine(3, ind.kdjJ, contKd, "#D81B60", { lineWidth: 2, priceFormat: { type: "custom", formatter: function (v) { return v.toFixed(0); } } });
    addSubLine(3, ind.stochShort, contKd, "#00BCD4");
    addSubLine(3, ind.stochLong, contKd, "#F9A825");
    [85, 30, 13].forEach(function (lv) { try { sJ.createPriceLine({ price: lv, color: pal.dim, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: false, title: "" }); } catch (e) {} });
    subPanes = 3;
    setPaneMargins(1); setPaneMargins(2); setPaneMargins(3);
    lastLegend = [{ key: "main", pane: 0, parts: [["价格", fmt(kd[kd.length - 1].close), pal.line2], ["均价", fmt(kd[kd.length - 1].avg), pal.line1]] }];
  }

  var lastLegend = [];
  function fmt(v, d) { return (v == null || isNaN(+v)) ? "-" : (+v).toFixed(d == null ? 2 : d); }
  function fmtYi(v) { return (v == null || isNaN(+v)) ? "-" : (Math.abs(+v) >= 1e8 ? ((+v) / 1e8).toFixed(2) + "亿" : ((+v) / 1e4).toFixed(0) + "万"); }
  // 2026-10-26：新指标重算缓存（legendRows 在每次十字线移动都会被调，缠论是 O(n) 多阶段，必须缓存）
  // 2026-11-02 修（主人报「缠论时常对不上 K 线，拖一下屏才对齐」）：
  //   旧 key 只有「根数 + 首末时间 + 参数」——换下一只票时 240 根日线的首末日期与根数
  //   常常**完全一样**，于是上一只票的缠论结果被直接复用：笔/线段/中枢画在另一只票的价格区间，
  //   主图价格轴被拉宽、整组缠论与 K 线错位；左拖一下（根数变了）缓存才失效 → 「拖一下才对上」。
  //   新 key 补「标的码 + 周期 + 采样收盘和」，换票 / 翻页 / 盘中数据修正都会失效重算。
  var _stCache = { key: null, val: null }, _chanCache = { key: null, val: null };
  function kdCacheKey(kd, cfg) {
    var n = kd.length, step = n > 24 ? Math.floor(n / 24) : 1, sig = 0;
    for (var i = 0; i < n; i += step) sig += (+kd[i].close || 0);
    return (cur && cur.code ? cur.code : "") + "|" + (cur && cur.period ? cur.period : "") + "|" +
      n + "|" + (n ? kd[0].timestamp : 0) + "|" + (n ? kd[n - 1].timestamp : 0) + "|" +
      Math.round(sig * 1000) + "|" + JSON.stringify(cfg || {});
  }
  function cachedSupertrend(kd, cfg) {
    var k = kdCacheKey(kd, cfg);
    if (_stCache.key === k && _stCache.val) return _stCache.val;
    _stCache = { key: k, val: supertrendKd(kd, cfg) };
    return _stCache.val;
  }
  function cachedChanlun(kd, cfg) {
    var k = kdCacheKey(kd, cfg);
    if (_chanCache.key === k && _chanCache.val) return _chanCache.val;
    _chanCache = { key: k, val: chanlunKd(kd, cfg) };
    return _chanCache.val;
  }
  function legendRows(kd, ind, rsi, idx) {
    var i = (idx == null) ? kd.length - 1 : idx;
    if (i < 0 || i >= kd.length) i = kd.length - 1;
    if (i < 0) return [];
    if (!ind) ind = {};   // 防御：首绘前/竞态窗口 ind 未就绪时不抛（各值显示 “-”）
    // 防御（2026-10-08）：ind 为空对象或字段缺失时，`ind.trendShort[i]` 会抛
    //   “Cannot read properties of undefined (reading '<i>')”——该异常从 LC 的
    //   setData/applyOptions 同步回调里冒出 → 整次 renderDaily 中断（副图窗全丢）。
    //   逐字段取安全数组，缺失一律当空数组（各值显示 “-”）。
    var A = function (a) { return Array.isArray(a) ? a : []; };
    var tS = A(ind.trendShort), tL = A(ind.trendLong);
    var am10 = A(ind.amountMA10), am20 = A(ind.amountMA20);
    var kJ = A(ind.kdjJ), kS = A(ind.stochShort), kL = A(ind.stochLong);
    var brickA = A(ind.brick);
    var mDif = A(ind.macdDif), mDea = A(ind.macdDea), mHist = A(ind.macdHist);
    var rsiA = rsi || [];
    var rows = [];
    var dt = DEFAULTS.main.defaultTrend;
    var parts = [];
    if (dt.enabled) { parts.push([dt.lines[0].label || "短线", fmt(dt.lines[0].visible === false ? null : tS[i]), dt.lines[0].color]); parts.push([dt.lines[1].label || "长线", fmt(dt.lines[1].visible === false ? null : tL[i]), dt.lines[1].color]); }
    if (DEFAULTS.main.ma.enabled) DEFAULTS.main.ma.lines.forEach(function (l) { if (l.visible !== false) parts.push([l.label, fmt(smaVals(kd, l.period)[i]), l.color]); });
    if (DEFAULTS.main.ma2.enabled) DEFAULTS.main.ma2.lines.forEach(function (l) { if (l.visible !== false) parts.push([l.label, fmt(smaVals(kd, l.period)[i]), l.color]); });
    if (DEFAULTS.main.boll.enabled) { var bo = bollCalc(kd, DEFAULTS.main.boll.period, DEFAULTS.main.boll.multiplier); parts.push(["上", fmt(bo.up[i]), DEFAULTS.main.boll.colors.upper], ["轴", fmt(bo.mid[i]), DEFAULTS.main.boll.colors.middle], ["下", fmt(bo.dn[i]), DEFAULTS.main.boll.colors.lower]); }
    // 2026-10-26 新指标图例（图例=图元同色）；重算走缓存，避免十字线每次移动重算缠论
    var stc = DEFAULTS.main.supertrend;
    if (stc && stc.enabled) {
      var stvL = cachedSupertrend(kd, stc);
      var stCol = (stvL.dir[i] === 1) ? ((pal || {}).up || "#ff5b5b") : ((pal || {}).down || "#35c97f");
      parts.push(["ST(" + (stc.period || 10) + "," + (stc.mult === undefined ? 3 : stc.mult) + ")",
        fmt(stvL.dir[i] === 1 ? stvL.lower[i] : stvL.upper[i]) + " " + (stvL.dir[i] === 1 ? "多" : "空"), stCol]);
    }
    var chc = DEFAULTS.main.chanlun;
    if (chc && chc.enabled) {
      var chL = cachedChanlun(kd, chc);
      if (chc.showPens !== false) parts.push(["笔", String(chL.counts.pens), chanPenColor()]);
      if (chc.showSegs !== false) parts.push(["线段", String(chL.counts.segs), chanSegColor()]);
      if (chc.boxPen !== false || chc.boxSeg !== false) {
        parts.push(["中枢", (chc.boxPen !== false ? "笔" + chL.counts.penPivots : "") + (chc.boxSeg !== false ? (chc.boxPen !== false ? "/" : "") + "线" + chL.counts.segPivots : ""), CHAN_SEG_BOX_COLOR]);
      }
      // 2026-11-13 夏天：趋势读数（不画图形）+ 买卖点计数
      if (chc.showTrend) {
        var trd = chL.trend;
        parts.push(["趋势", trd === "up" ? "上涨" : (trd === "down" ? "下跌" : "盘整"),
          trd === "up" ? ((pal || {}).up || "#ff5b5b") : (trd === "down" ? ((pal || {}).down || "#35c97f") : (pal || {}).neutral || "#9CA3AF")]);
      }
      // 2026-11-13 晚：买卖点标注口径带在图例上，避免把「确认日」误读成极值日
      var bsSfx = (chc.bspAnchor === "confirm") ? "(确认日)" : "";
      if (chc.showSegBSP) parts.push(["线段买卖点" + bsSfx, String(chL.counts.bspSeg), (pal || {}).dim || "#6B7C99"]);
      if (chc.showPenBSP) parts.push(["笔买卖点" + bsSfx, String(chL.counts.bspPen), (pal || {}).dim || "#6B7C99"]);
    }
    rows.push({ key: "main", parts: parts });
    DEFAULTS.sub.paneOrder.forEach(function (key) {
      if (!subOn(key, kd)) return;
      var p = [];
      if (key === "amount") {
        p = [["成交额", fmtYi(kd[i].amount), pal.dim], ["MA10", fmtYi(am10[i]), pal.line2], ["MA20", fmtYi(am20[i]), "#FB8C00"]];
        var vv = virtOf(kd);
        if (vv && i === vv.idx && kd[i].amount != null) p.push(["虚拟", fmtYi(kd[i].amount / vv.p), pal.line2]);
      }
      else if (key === "amv") p = [["活跃市值", fmt(kd[i].amv, 0), "#ff5b5b"], ["MA10", fmt(kd[i].amvMa, 0), "#ffd166"], ["白线", fmt(kd[i].amvWhite, 0), pal.white]];
      else if (key === "mf") p = [["主力资金", (function () { var m = kd[i].mf; return m && m.mfMain != null ? fmtYi(m.mfMain * 1e4) : "-"; })(), (kd[i].mf && kd[i].mf.mfMain != null && kd[i].mf.mfMain < 0) ? pal.down : pal.up], ["主买", (function () { var m = kd[i].mf; return m && m.mfBuy != null ? fmtYi(m.mfBuy * 1e4) : "-"; })(), pal.mfYellow], ["占成交", (function () { var m = kd[i].mf; return m && m.mfZc != null ? fmt(m.mfZc) + "%" : "-"; })(), pal.mfOrange], ["占流通", (function () { var m = kd[i].mf; return m && m.mfZlt != null ? fmt(m.mfZlt) + "‰" : "-"; })(), pal.mfOrange], ["Q(" + (DEFAULTS.sub.mfLookback || 20) + ")", (function () { var m = kd[i].mf; return m && m.mfQ != null ? fmt(m.mfQ) : "-"; })(), pal.mfOrange]];
      else if (key === "kdj") p = [["J", fmt(kJ[i]), "#D81B60"], ["单针短", fmt(kS[i]), "#00BCD4"], ["单针长", fmt(kL[i]), "#F9A825"]];
      else if (key === "brick") p = [["砖形图", fmt(brickA[i]), pal.dim]];
      else if (key === "macd") p = [["DIF", fmt(mDif[i], 3), "#4FC3F7"], ["DEA", fmt(mDea[i], 3), "#F9A825"], ["HIST", fmt(mHist[i], 3), pal.dim]];
      else if (key === "rsi") p = DEFAULTS.sub.rsi.lines.map(function (l, k) { return l.visible === false ? null : [l.label, fmt((rsiA[k] || [])[i]), l.color]; }).filter(Boolean);
      rows.push({ key: key, parts: p });
    });
    return rows;
  }
  function renderLegend(hoverIdx) {
    var box = $("kLegend"); if (!box) return;
    if (!lastLegend.length) { box.innerHTML = ""; return; }
    // 图例容器覆盖图表区（相对 .kbox 定位）→ 每行再按各窗 top 绝对定位
    var cbox = $("klineChart");
    if (cbox) {
      box.style.left = (cbox.offsetLeft + 8) + "px"; box.style.top = cbox.offsetTop + "px";
      box.style.width = cbox.clientWidth + "px"; box.style.height = cbox.clientHeight + "px";
      box.style.right = "auto"; box.style.bottom = "auto";
    }
    var panes = (chart && chart.panes) ? chart.panes() : [];
    var tops = [], acc = 0;
    for (var pi = 0; pi < panes.length; pi++) { tops.push(acc); acc += (panes[pi].getHeight ? panes[pi].getHeight() : 0); }
    // 2026-10-16：图例行 → pane **按指标 key 定位**（不再默认按行序号 = pane 序号）。
    //   优先取**上次建窗的 pane key 清单** `_subPaneKeys`（与 buildSubsPlan 完全同源、无重算误差）；
    //   不可用时回退按 paneOrder + subOn 重算。⇒ 增删副图/拖动排序后，每行图例仍跟着自己那一格。
    var paneIdx = { main: 0 };
    var _keys = _subPaneKeys;
    if (!_keys) { _keys = []; DEFAULTS.sub.paneOrder.forEach(function (k2) { if (subOn(k2, lastKd)) _keys.push(k2); }); }
    _keys.forEach(function (k2, i2) { paneIdx[k2] = i2 + 1; });
    var seg = function (l, v, c) { return '<span style="color:' + (c || pal.dim) + '">' + esc(l) + ':' + esc(v) + "</span>"; };
    var html = "";
    for (var r = 0; r < lastLegend.length; r++) {
      var rowObj = lastLegend[r] || {};
      var parts = rowObj.parts || (Array.isArray(rowObj) ? rowObj : []);
      var i = (rowObj.pane != null) ? rowObj.pane : ((rowObj.key != null && paneIdx[rowObj.key] != null) ? paneIdx[rowObj.key] : r);
      var t = (tops[i] != null) ? tops[i] : (tops.length ? tops[tops.length - 1] : 0);
      html += '<div style="position:absolute;left:8px;top:' + (t + 4) + 'px">' + parts.map(function (a) { return seg(a[0], a[1], a[2]); }).join('<span style="margin:0 .6em;color:' + pal.dim + '">·</span>') + "</div>";
    }
    box.innerHTML = html;
  }
  // 光标移动 → 按悬停根重建**全部**图例行（主图 + 各副图）；离开 → 回末尾根
  function updateLegendAt(idx) {
    if (!lastKd || !lastKd.length) return;
    // 首绘竞态（2026-10-08）：lastInd 尚未就绪时不重算图例——此刻 LC 会在 setData/applyOptions
    //   内同步回放十字线事件，用空 ind 重算必抛（见 legendRows 注释）。renderDaily 末尾会补。
    if (!lastInd) return;
    lastLegend = legendRows(lastKd, lastInd, lastRsi, idx);
    renderLegend();
  }

  // 翻页黄白线重算（2026-10-12 主人报「翻页均线中间漏计算」）：服务端黄白线按**每次请求窗口**
  //   独立算（EMA 种子=页首、MA114 前 113 根 None）→ 拼接后每页边界白线跳变、黄线断一段。
  //   口径与 common/indicators.py 一致：EMA 种子=首值、α=2/(n+1)；MA 前 n-1 项 None；
  //   黄线 = (MA14+MA28+MA57+MA114)/4 任一窗口不足 → None。全量重算 ⇒ 整条线连续。
  var YELLOW_PERIODS = [14, 28, 57, 114];
  function maLine(vals, n) {
    var out = new Array(vals.length).fill(null), s = 0;
    for (var i = 0; i < vals.length; i++) {
      s += vals[i];
      if (i >= n) s -= vals[i - n];
      if (i >= n - 1) out[i] = s / n;
    }
    return out;
  }
  function recalcYellowWhite(kd) {
    if (!kd || !kd.length) return;
    var L = kd.length;
    var white = new Array(L), inner = null;
    for (var i = 0; i < L; i++) {
      var c = kd[i].close;
      inner = (i === 0) ? c : Dt(c, inner, 10);
      white[i] = (i === 0) ? inner : Dt(inner, white[i - 1], 10);
    }
    var closes = kd.map(function (k) { return k.close; });
    var mas = YELLOW_PERIODS.map(function (n) { return maLine(closes, n); });
    for (var j = 0; j < L; j++) {
      var p0 = mas[0][j], p1 = mas[1][j], p2 = mas[2][j], p3 = mas[3][j];
      kd[j].yellow = (p0 == null || p1 == null || p2 == null || p3 == null) ? null : (p0 + p1 + p2 + p3) / 4;
      kd[j].white = white[j];
    }
  }

  // ================= 渲染 =================
  function renderDaily(kd, preserve) {
    lastKd = kd;
    _vpMerged = null;                     // 2026-11-11：日线数据变了 → 区间成交量的合并 bars 失效
    _vpLineEpoch++; _vpLineCache = {};    // 价值区线的缓存同步失效
    _vpSchedule(900);                     // 有区间成交量框时补分钟数据（无框直接返回）
    var _ap = $("kauctionCanvas"); if (_ap) _ap.style.display = "none";   // 竞价面板仅分时（残留清理）
    if (preserve) recalcYellowWhite(kd);   // 翻页：服务端黄白线页边界断/跳 → 前端全量重算（口径同服务端）
    barsByLcTime = {}; idxByLcTime = {};
    kd.forEach(function (k, i) { var t = lcTime(k.timestamp); barsByLcTime[t] = k; idxByLcTime[t] = i; });
    setPaneMargins(0);   // 主图 pane 缩小上下边距 → 蜡烛填满窗高（图例/行业叠加在 K 线上）
    // 2026-10-28（主人报「区间成交量测量后不显示成交量」）：库的 vp 分档读 bar.volume，
    //   蜡烛数据不带 volume → 每档全 0 → 画出空框。这里额外带上 volume（LC 忽略未知字段，不影响 K 线）。
    sCandle.setData(kd.map(function (k) { return { time: lcTime(k.timestamp), open: k.open, high: k.high, low: k.low, close: k.close, volume: k.volume }; }));
    // 2026-11-04 注：这里**不能**清叠加。buildMain 在左拖翻页 / 缩放 / 改指标时都会被调，
    //   一清就变成「一拖动叠加就没了」。只在换周期时清（见 setPeriod），换票保留（日期对得上）。
    sYellow.setData(kd.filter(function (k) { return k.yellow != null; }).map(function (k) { return { time: lcTime(k.timestamp), value: k.yellow }; }));
    sWhite.setData(kd.filter(function (k) { return k.white != null; }).map(function (k) { return { time: lcTime(k.timestamp), value: k.white }; }));
    buildMain(kd, preserve);
    lastInd = calcInd(kd); lastRsi = Ti(kd, rsiPeriods());
    buildSubs(kd, lastInd, lastRsi, preserve);
    // 副图窗高重施已下沉到 buildSubs 的全拆建路径（2026-10-14）：构成变化（含切模板/副图开关/
    //   排序）一律重施；preserve（翻页）零拆建不重施（重施会闪）。此处不再重复调度。
    renderLegend();
    applyMarkers(kd, "day", null);
    notifyBarsLoaded();     // 2026-11-12：数据/周期重建会把自绘价标清空 → 通知外部重挂附加线（预警标记/成本/委托）
    applyAdjust(kd);
    if (!preserve) drawChips();   // preserve（翻页）：筹码按悬停列重算，翻页不变列 → 跳过重绘（防闪）
    attachBg();          // 多空背景带（2026-10-07）：数据变了重建图元
    attachDongneng();    // 动能K 染色（2026-11-02）：开关/周期/数据变了一律重建
    try { _ddSyncVpRows(); } catch (e) { /* 分档归一失败不影响画图 */ }
  }
  // 2026-11-12：数据/周期重建会清空自绘价标（_ownLabels），附加线（预警/成本/委托/条件单）
  //   需要由外部重挂。用回调巧点而不是让本文件认识 KOrder（旧模块间只靠 window 串链）。
  function notifyBarsLoaded() {
    try {
      var app = window.KLineApp;
      if (app && typeof app.onBarsLoaded === "function") app.onBarsLoaded();
    } catch (e) {}
  }
  function fadeSwap(fn) {
    // 双 rAF 保证「淡入」发生在浏览器真正提交新帧之后（对方向同款；单 rAF 会与 setData 同帧而不生效）
    var el = $("klineChart");
    if (!el) { fn(); return; }
    el.style.transition = "none";
    el.style.opacity = "0";
    try {
      fn();
    } finally {
      window.requestAnimationFrame(function () {
        window.requestAnimationFrame(function () {
          el.style.transition = "opacity 180ms ease-out";
          el.style.opacity = "1";
        });
      });
    }
  }
  function draw(p, soft) {
    var c = ensureChart(); if (!c) return;
    renderTopLeft(p);
    // 2026-10-12：只有分时 t 走分时链；分钟档（m1/m5/m15/m30/m60）与日/周同走下面的蜡烛链
    //   （禁走分时分支——分时会清空蜡烛 series 并把时间轴换成 1m 点，与分钟 K 线语义冲突）。
    if (cur.period === "t") { drawIntraday(p); return; }
    setIntradayMain(false);
    hqHide();   // 2026-10-13：切回日/周/分钟档 → 销毁 HQChart 实例并恢复 LC 容器（分时态不残留）
    var incoming = (p && Array.isArray(p.bars)) ? p.bars : [];
    // 刷新保全已加载的更早历史：保留早于新窗口首根的旧 bar（防 30s 刷新丢掉左拖加载的历史）
    if (lastBars.length && incoming.length) {
      var incEarliest = String(incoming[0].t).replace(/\D/g, "").slice(0, 8);
      var older = lastBars.filter(function (b) { return String(b.t).replace(/\D/g, "").slice(0, 8) < incEarliest; });
      lastBars = older.concat(incoming);
    } else {
      lastBars = incoming;
    }
    var r = payloadToChart(p);
    mergeMf(p);
    var kd = toKLineData(lastBars);
    // 2026-10-17（主人「静默失败零容忍」）：服务端回 200 但 bars 为空（该标的在数据源无日线，
    //   实测 sh932000 中证2000：eltdx bars=0 且未落 ths_index.db）→ 必须**显式说明无数据**，
    //   不允许出现「看着能点、点开是空图 + 0 根」的静默失败。有码可点 ≠ 有数据可画。
    if (!kd.length) {
      try { renderDaily(kd); } catch (e) { /* 空图也照常清理旧 series */ }
      // 2026-10-19 主人：某周期数据源取不到 → 直接在**K 线图上**显示「该周期不可用」，
      //   不是只置灰按钮、也不是只在状态行写一句（图上空着像坏了）。
      //   判据来自服务端 period_unavailable（不写死周期名）⇒ 上游修好后自动恢复正常显示。
      if (r && r.periodUnavailable) {
        // 先把残留清干净：空数据时若不清，上一周期的图例（短/长线、成交额、活跃市值…）会留在图上，
        //   看着像「周线还在画」。renderDaily([]) 会重建空 series，图例/筹码/背景带需单独收。
        lastLegend = [];
        lastKd = null; lastInd = null; lastRsi = null;
        try { renderLegend(); } catch (e) {}
        try { detachBg(); } catch (e) {}
        try { detachDongneng(); } catch (e) {}
        try { var cp = $("kchipCanvas"); if (cp) cp.style.display = "none"; } catch (e) {}
        try { renderXLabel(null); } catch (e) {}
        try { renderTopLeft({}); } catch (e) {}
        showChartNotice((PERIOD_CN[cur.period] || cur.period) + "数据不可用",
          (r.unavailableReason || "数据源当前未提供该周期") + "\n不用其他周期数据冒充。可切回日线查看。");
        setStatus((PERIOD_CN[cur.period] || cur.period) + "不可用：" + (r.unavailableReason || "数据源未提供"));
        return;
      }
      setStatus("无 K 线数据（" + (cur.name || "") + " " + (cur.code || "") +
        "：数据源未覆盖该标的日线" + (r && r.stale ? "，stale" : "") + "）");
      return;
    }
    hideChartNotice();   // 有数据 → 收掉任何残留提示
    // 2026-10-17：软刷且数据未变 → 直接跳过重绘（连 setData 都不发，零闪烁）
    if (soft) {
      var tail = kd.length ? String(kd[kd.length - 1].timestamp || "") : "";
      var sig = (cur.code || "") + "|" + cur.period + "|" + kd.length + "|" + tail + "|" + (r && r.asof ? r.asof : "");
      if (sig === cur._drawSig) {
        setStatus(["前复权", kd.length + " 根", (r && r.asof ? "至 " + r.asof : ""), "无新数据"].filter(Boolean).join(" ｜ "));
        return;
      }
      cur._drawSig = sig;
    } else {
      cur._drawSig = "";
    }
    try {
      // 2026-10-17（对齐 touzikexue）：结构变更（首绘/切票/切周期/强制刷）时，
      //   先把容器淡到 0 → 同步换数据 → 双 rAF 淡回（180ms ease-out）。
      //   重绘那一帧在 opacity≈0 里发生，用户看不到 → 「无感切换」；软刷仍走增量不淡。
      if (soft) renderDaily(kd, true);
      else fadeSwap(function () { renderDaily(kd, false); });
    } catch (e) { setStatus("渲染失败：" + e.message); return; }
    // 2026-10-17：视口只在首绘/切票/切周期设定；软刷不得重置（否则 30s 轮询一跳 = 主人报的「闪烁」）
    if (!soft) applyDefaultVisibleBars(kd.length);
    // 2026-10-08（主人）：状态行长度受限——周期已由顶部按钮选中态表达，故不再前缀「日线/周线」。
    var parts = [cur.isIndex ? "板块指数" : "前复权", kd.length + " 根"];
    if (r.asof) parts.push("至 " + r.asof);
    if (r.stale) parts.push("⚠ 数据可能不新鲜（stale）");
    if (cur.trades && cur.trades.length) parts.push("买卖点 " + cur.trades.length + " 个");
    setStatus(parts.join(" ｜ ") + dataBoundNote());
  }
  function setIntradayMain(on) {
    try { sCandle.applyOptions({ visible: !on }); } catch (e) {}
    if (on) {
      // 分时：隐藏日/周主图线（黄白线 + MA/布林）与复权图元 —— 否则残留跨月线（主人报「两条莫名其妙的线」）
      try { sYellow.applyOptions({ visible: false }); sWhite.applyOptions({ visible: false }); } catch (e) {}
      clearMain();
      // 清空日/周 series 数据：否则其时间点会与分时分钟点合并进同一条时间轴，
      // 把分时的逻辑索引整体顶偏（实测分时起点落在逻辑 237）→ 懒加载阈值全对不上。
      try { sCandle.setData([]); } catch (e) {}
      try { sYellow.setData([]); } catch (e) {}
      try { sWhite.setData([]); } catch (e) {}
      if (adjPrim) { try { sCandle.detachPrimitive(adjPrim.prim); } catch (e) {} adjPrim = null; }
      if (!sPrice) sPrice = chart.addSeries(LC.LineSeries, lineOptions(pal.line2, 1.5), 0);
      if (!sAvg) sAvg = chart.addSeries(LC.LineSeries, lineOptions(pal.line1, 1, { lineStyle: LC.LineStyle.Dashed }), 0);
    } else {
      if (sPrice) { try { chart.removeSeries(sPrice); } catch (e) {} sPrice = null; }
      if (sAvg) { try { chart.removeSeries(sAvg); } catch (e) {} sAvg = null; }
    }
  }
  // ================= 分时改 HQChart（2026-10-13） =================
  // 边界：日/周/分钟档仍走上面的 LC 蜡烛链（本段零改动）；**只有分时 t** 交 HQChart 渲染。
  //   · 容器：#hq_minute（index.html 弹窗模板，默认 display:none）与 #klineChart 同占位互斥；
  //   · 协议：三要素（buildRecvData / buildBefore / applyTdxAuctionStyle）**原样移植**自
  //     engine/web/hqchart_eval.html（已验收：Ver2 before 协议 + 白点线 + 竞价区宽 240px）；
  //   · 数据：复用 load() 已取的 /api/intraday payload，**不二次请求**（同源同一次取数）。
  //
  // 【关键坑 · 必须 PreventDefault=1】HQChart 的 JSNetwork.HttpRequest 用**裸标识符 $** 调 $.ajax。
  //   本页（index.html）顶层有 `const $ = (s)=>document.querySelector(s)`——全局词法声明优先于
  //   window.$，把 jQuery 的 $ 遮蔽掉 ⇒ 库内 HTTP 兜底路径必抛「$.ajax is not a function」。
  //   评估页 hqchart_eval.html 没有这个 const $，所以没暴露。对策：NetworkFilter 里**所有**请求
  //   一律 req.PreventDefault=1，拦死库内 HTTP 兜底（数据由我们喂，本就不该发请求）。
  //
  // 【销毁】库的 ChartDestroy() 只停轮询/拆弹窗/摘事件，**不摘 canvas、不 disconnect
  //   ResizeObserver**（bundle 内无 disconnect 调用）⇒ 自己清 innerHTML；且**不开** EnableResize
  //   （默认 undefined），改由本模块自建 ResizeObserver 并在销毁时 disconnect，避免观察器泄漏。
  var hqChart = null, hqSymbol = null, hqDate = null, hqPayload = null, hqResizeObs = null;
  var hqBsCanvas = null, hqBsCtx = null, hqBsCount = 0;   // 买卖点覆盖层（2026-10-14）
  var hqBsHits = [];                                      // 标记命中区（悬停详情用；坐标=CSS px）
  var hqVisible = false;        // 分时态标志：hqHide 幂等短路用（防日/周轮询重复写 DOM）
  var hqNoAuctionEl = null;     // 「该日无竞价数据」标注层（2026-10-16；竞价快照仅回溯约 14 个月）
  var HQ_AUCTION_WIDTH = 240;   // 左侧竞价区宽(px)：~150 个秒级快照 → 约 1.6px/点，量柱可分辨

  function hqReady() { return !!(window.JSChart && typeof window.JSChart.Init === "function"); }

  // /api/intraday payload → HQChart RecvMinuteData 期望结构（源码 JsonDataToMinuteData 反推）：
  //   { stock: [{ symbol, name, yclose, minute: [{ time:"HHMMSS", price, open?, vol, amount, avprice }] }] }
  function hqBuildRecvData(p) {
    p = p || {};
    var minute = [];
    ((p.points) || []).forEach(function (pt) {
      var t = String(pt.t).replace(/\D/g, "");
      minute.push({
        time: t.length === 4 ? (t + "00") : t,   // HQChart 分钟 time='HHMMSS'（容忍 HHMM，统一补秒）
        price: pt.close, open: pt.close, high: pt.close, low: pt.close,
        vol: (pt.volume || 0) / 100,             // 股 → 手（HQChart 走势图量单位=手）
        amount: pt.amount || 0,
        avprice: (pt.avg == null ? null : pt.avg),
      });
    });
    return {
      dataType: 0,
      stock: [{
        symbol: p.code, name: p.code,
        date: p.date,            // HQChart 内部 date.toString()（undefined 会抛）
        yclose: p.prev_close || (p.points && p.points[0] ? p.points[0].close : null),
        minute: minute,
      }],
    };
  }

  // 集合竞价段 → HQChart「盘前」协议（源码 MinuteChartContainer.JsonDataToBeforeOpenData 反推）。
  //
  // 【为什么要 beforeinfo】Ver/TotalCount 的默认值是 Ver=1、TotalCount=15，只有显式给
  //   stock[0].beforeinfo={ver,totalcount} 才会切到 Ver2：
  //   · Ver1 分支只画 Vol[0] 单柱、没有价格白点 → 画不出通达信竞价三要素；
  //   · x 坐标 = border.Left + LeftExtendWidth*index/(TotalCount-1)，TotalCount≠Data.length
  //     会把整段点位压扁到左缘几个像素 / 溢出（原来没给 beforeinfo，等于喂了 Ver1+15 槽）。
  //
  // 【Ver2 数组字段】before[i] = [time, price, vol0, vol1, colorID, totalVol?, date?]
  //   · time    ：HHMMSS 的**数字**（如 91506）。引擎 FormatTimeString(v,"HH:MM:SS") 按
  //               hour=v/1e4, minute=v%1e4/100, second=v%100 解，所以不能带前导 0 字符串。
  //   · price   ：虚拟撮合价 → 白点线（Ver2 且 BeforePoint.Radius>0 时逐点画实心圆）。
  //   · vol0    ：**下柱** = 匹配量（引擎 moveTo(x,y)→lineTo(x,yBottom)，自值往下挂）。
  //   · vol1    ：**上柱** = 未匹配量（引擎镜像到 border.TopEx 自上往下挂）。
  //   · colorID ：GetBarColor → 0=灰 1=红 2=绿；两柱共用同一个色（库协议每点只有一个 ColorID）。
  //   · 单位    ：喂**股**。引擎 unit=MARKET_SUFFIX_NAME.GetVolUnit(symbol)=100（SHSZ），
  //               柱高=vol/100（手），VolMax=max(vol0+vol1)/100，两边同口径。
  //   · totalVol(jsData[5]) 省略 → 引擎自行取 vol0+vol1 参与 VolMax 求最大，无需自己算。
  //               （不显式给，是为了让 VolMax 覆盖两柱之和；只按 vol0 算会让上柱冲出画框。）
  //   · colorID 取值优先级：
  //       ① un_dir=+1/-1（eltdx 源，权威）→ 红/绿，买强/卖强；
  //       ② 无方向但有未匹配量 → 灰（不猜方向）；
  //       ③ 该点只有匹配量柱（QMT 源无未匹配量）→ 按撮合价 vs 昨收定色（通达信量柱惯例），
  //          价格/昨收都是真实字段，不构成编造。
  function hqBuildBefore(p) {
    p = p || {};
    var raw = p.auction || [];
    var yclose = Number(p.prev_close);
    var items = [];
    for (var i = 0; i < raw.length; ++i) {
      var a = raw[i];
      var d = String(a.t || "").replace(/\D/g, "");
      var hhmmss = d.length >= 14 ? d.slice(8, 14) : d;    // '20261009 09:15:06' → '091506'
      var time = parseInt(hhmmss, 10);                     // 91506
      var price = Number(a.price);
      if (!(time > 0) || !(price > 0)) continue;           // 无时/无价快照丢弃（不编造）
      var matched = Number(a.matched != null ? a.matched : a.volume);   // 下柱：匹配量（股）
      var unmatched = Number(a.unmatched);                             // 上柱：未匹配量（股）
      if (!(matched > 0)) matched = 0;
      if (!(unmatched > 0)) unmatched = 0;
      var colorID;
      if (a.un_dir === 1) colorID = 1;                     // 买方强 → 红
      else if (a.un_dir === -1) colorID = 2;               // 卖方强 → 绿
      else if (unmatched > 0) colorID = 0;                 // 有量无方向 → 灰（不猜）
      else if (yclose > 0) colorID = (price < yclose) ? 2 : 1;   // 只有匹配量柱：按价 vs 昨收
      else colorID = 0;                                    // 昨收也缺 → 灰（不猜）
      items.push([time, price, matched, unmatched, colorID]);
    }
    return {
      before: items,
      beforeinfo: { ver: 2, totalcount: items.length > 0 ? items.length : 1 },
    };
  }

  // 通达信竞价形态对齐：价格「白点线」。
  // 库默认主题 Minute.Before.LineColor=rgb(50,171,205)、Point.Color=rgb(65,105,225)（蓝），
  // 需在 JSChart.Init **之前**改资源——画笔构造时就把这两个值抄进了实例
  // （ChartMinutePriceLine 的 BeforeLineColor / BeforePoint=CloneData(...)），Init 后改无效。
  function hqApplyTdxAuctionStyle() {
    var res = (window.JSChart && window.JSChart.GetResource && window.JSChart.GetResource()) || null;
    if (!res || !res.Minute) return false;
    if (!res.Minute.Before) res.Minute.Before = {};
    var bf = res.Minute.Before;
    // 主题自适应（2026-10-13 主人指正：白色主题下暗色写死全反了）：
    //   从 CSS 变量读当前主题色，HQChart 资源跟着面板主题走。
    //   palette() 已有 resolveCssVar，直接复用——dim=坐标文字、white=前景、grid=分隔线。
    var p = palette();
    var isDark = _isDarkTheme();
    bf.LineColor = isDark ? "rgb(255,255,255)" : "rgb(30,30,30)";
    if (!bf.Point) bf.Point = {};
    bf.Point.Color = bf.LineColor;
    bf.Point.Radius = 2;
    // 竞价区蒙板：暗色→白微透，亮色→黑微透（同色系低存在感区分）
    bf.BGColor = isDark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.06)";
    if (res.FrameLogo) res.FrameLogo.Text = null;
    var m = res.Minute;
    m.PriceColor = isDark ? "rgb(240,240,245)" : "rgb(30,30,30)";
    m.AvPriceColor = "rgb(255,200,60)";                      // 均价线：黄（通达信惯例，两主题通用）
    delete m.VolBarColor;                                    // 量柱颜色：走 UpBarColor/DownBarColor 红绿判定
    m.FrameSplitTextColor = p.dim || (isDark ? "rgb(180,185,195)" : "rgb(100,105,115)");
    res.FrameBorderPen = isDark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.08)";
    res.FrameSplitPen = res.FrameBorderPen;
    res.MultiDayBorderPen = res.FrameBorderPen;
    if (res.Index) { res.Index.TitleColor = p.dim || (isDark ? "rgb(180,185,195)" : "rgb(100,105,115)"); }
    res.BGColor = "rgba(0,0,0,0)";
    res.FrameTitleBGColor = "rgba(0,0,0,0)";
    return true;
  }
  // ---- HQChart 主题资源（v5 · 2026-10-20 主人报「分时图不随主题变色」）----------------
  // 库的默认资源是硬编码深灰（DefaultTextColor=rgb(43,54,69)、Title.*=同色、FrameSplitTextColor
  // =rgb(117,125,129)…），在暗色面板上对比度低。hqApplyTdxAuctionStyle 只覆盖了竞价区与少量字段。
  // 这里补一套「主配色」资源，按当前主题从 CSS 变量取色：
  //   · Init 前调用 → 画笔构造时抄进实例（首次生效）；
  //   · 切主题时调用 → 改 g_JSChartResource 后走实例的 ReloadResource(option) 逐画笔重抄 + Draw() 重绘。
  function hqThemeResource() {
    var p = palette();
    var dark = _isDarkTheme();
    var fg = p.white || (dark ? "#e8eaed" : "#1d1d1f");        // 主文字
    var dim = p.dim || (dark ? "rgb(180,185,195)" : "rgb(100,105,115)");
    var grid = p.grid || (dark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.08)");
    var up = p.up || (dark ? "#ff6b62" : "#d70015");
    var down = p.down || (dark ? "#4ad684" : "#1f7a35");
    var res = (window.JSChart && window.JSChart.GetResource && window.JSChart.GetResource()) || null;
    if (!res) return null;
    // ① 全局文字/字体
    res.DefaultTextColor = fg;
    res.IndexTitleColor = fg;
    res.IndexTitleBGColor = "rgba(0,0,0,0)";
    res.IndexTitleBorderColor = grid;
    // ② 标题（图表左上角的名称/价格/涨跌/成交额等）
    if (!res.Title) res.Title = {};
    var T = res.Title;
    T.NameColor = fg; T.VolColor = fg; T.AmountColor = fg; T.DateTimeColor = dim;
    T.TradeIndexColor = dim; T.ColorIndexColor = dim; T.SettingColor = dim;
    T.TurnoverRateColor = dim; T.PositionColor = dim;
    if (res.IndexTitle && res.IndexTitle.NameArrow) res.IndexTitle.NameArrow.Color = dim;
    // ③ 坐标轴刻度文字 / 分隔网格
    res.FrameSplitTextColor = dim;
    res.FrameBorderPen = grid;
    res.FrameSplitPen = grid;
    res.MultiDayBorderPen = grid;
    res.FrameTitleBGColor = "rgba(0,0,0,0)";
    res.BGColor = "rgba(0,0,0,0)";
    // ④ 涨跌文字/柱（跟随面板 up/down，两主题都不刺眼）
    res.UpTextColor = up;
    res.DownTextColor = down;
    res.UnchagneTextColor = fg;
    res.UpBarColor = up;
    res.DownBarColor = down;
    res.UnchagneBarColor = dim;
    res.EmptyBarBGColor = dark ? "rgba(255,255,255,0.04)" : "rgba(0,0,0,0.03)";
    // ⑤ 分时主图（价格线/均价线/量柱标题）
    if (!res.Minute) res.Minute = {};
    res.Minute.PriceColor = dark ? "rgb(240,240,245)" : "rgb(30,30,30)";
    res.Minute.AvPriceColor = "rgb(255,200,60)";               // 均价线：黄（通达信惯例，两主题通用）
    res.Minute.VolTitleColor = dim;
    res.Minute.FrameSplitTextColor = dim;
    // ⑥ 最新价标签：底色用主题卡片色，文字反色
    if (!res.FrameLatestPrice) res.FrameLatestPrice = {};
    res.FrameLatestPrice.UpBarColor = up;
    res.FrameLatestPrice.DownBarColor = down;
    res.FrameLatestPrice.UnchagneBarColor = dim;
    res.FrameLatestPrice.EmptyBGColor = dark ? "#171e2e" : "#ffffff";
    res.FrameLatestPrice.TextColor = dark ? "#ffffff" : "#ffffff";
    // ⑦ 十字光标：主题前景色细线（跟随主题，暗底亮线、亮底暗线）
    if (res.CorssCursor) {
      if (res.CorssCursor.Pen) res.CorssCursor.Pen.Color = fg;
      if (res.CorssCursor.HPen) res.CorssCursor.HPen.Color = fg;
    }
    res.CursorPen = fg;
    return res;
  }

  // 切主题后让 HQChart 跟着换色并重绘（最小侵入：改共享资源 + 实例 ReloadResource + Draw）。
  //   ReloadResource(option) 内部会遍历 ChartPaint/Frame/Title/CorssCursor 逐项 ReloadResource，
  //   把 g_JSChartResource 的新值重新抄进画笔实例（绕开「资源必须在 Init 前写」的限制）。
  function hqApplyThemeResource() {
    if (!hqChart) return false;
    var res = hqThemeResource();
    if (!res) return false;
    try {
      if (typeof hqChart.ReloadResource === "function") {
        hqChart.ReloadResource({ Resource: res });
      }
      if (typeof hqChart.Draw === "function") hqChart.Draw();
    } catch (e) { return false; }
    return true;
  }

  // 亮/暗主题判定：读 --card 背景色的亮度（弹窗底色，两主题下分别为 #171e2e / 亮色系）
  function _isDarkTheme() {
    var cardColor = resolveCssVar("--card");
    if (!cardColor) return true;   // 默认按暗色（面板主流）
    var r = 0, g = 0, b = 0;
    var hex = /^#([0-9a-f]{6})$/i.exec(cardColor);
    if (hex) { var n = parseInt(hex[1], 16); r = (n >> 16) & 255; g = (n >> 8) & 255; b = n & 255; }
    else {
      var rgb = /^rgba?\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)/.exec(cardColor);
      if (rgb) { r = +rgb[1]; g = +rgb[2]; b = +rgb[3]; }
      else return true;
    }
    // 亮度公式（ITU-R BT.709）
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) < 128;
  }

  // NetworkFilter：拦死库内请求，数据全由 /api/intraday payload 回填。
  //   req.PreventDefault=1 见上方「关键坑」——库内 HTTP 兜底在本页必然抛（裸 $ 被 const $ 遮蔽）。
  //   注意：库的调用点是「先同步调 NetworkFilter，再查 obj.PreventDefault」⇒ 必须**在 callback 之前**
  //   置位（置位后即便 callback 抛错，也不会再落到库内 HTTP 兜底那条路）。
  function hqNetworkFilter(req, callback) {
    if (req) req.PreventDefault = 1;          // 无条件拦死：本页不发任何库内请求
    var out = { data: [] };
    try {
      if (req && req.Name === "MinuteChartContainer::RequestMinuteData") {
        var data = hqBuildRecvData(hqPayload);
        var bf = hqBuildBefore(hqPayload);
        data.stock[0].before = bf.before;              // 竞价段原始数组（Ver2）
        data.stock[0].beforeinfo = bf.beforeinfo;      // ← 关键：不给就是 Ver1 + TotalCount=15
        out = data;
      }
    } catch (e) { out = { data: [] }; }
    try { callback(out); } catch (e2) {}
  }

  // ================= 分时买卖点覆盖层（2026-10-14 补） =================
  // 背景：2026-10-13 分时改 HQChart 渲染后，旧链路的 applyMarkers(kd,"minute",date8) 不再被调用
  //   → 分时图上的 B/S 买卖点标记丢失（主人报障）。
  // 方案：HQChart 无买卖点标记 API，故在 #hq_minute 内叠一层**自绘 canvas**：
  //   · 几何全取自 HQChart 自身（主图 Frame.GetXFromIndex / GetYFromData，单位=CSS px，与容器同系）；
  //   · 订阅 ON_BEFORE_DRAW：库每次重绘（缩放/滚动/翻页/数据刷新/换尺寸）后同步重画，
  //     只画自己的 canvas，不碰库的 canvas、不改其内部状态；
  //   · 数据同源：cur.trades（/api/trades）+ DEFAULTS.tools.bs 开关，与日/周口径一致；
  //   · 时间匹配：分时 SourceData.Time='HHMMSS'，取 HHMM 精确匹配，无该根则回退到
  //     「不晚于该时刻的最后一根」（竞价时段成交落到首根，不丢点）。
  function hqEnsureBsCanvas(el) {
    el = el || $("hq_minute"); if (!el) return null;
    if (!hqBsCanvas || hqBsCanvas.parentNode !== el) {
      hqBsCanvas = document.createElement("canvas");
      hqBsCanvas.id = "hqBsCanvas";
      // 绝对定位覆盖全容器；pointer-events:none 不抢 HQChart 的鼠标交互（十字线/tooltip）
      hqBsCanvas.style.cssText = "position:absolute;left:0;top:0;z-index:20;pointer-events:none;";
      el.appendChild(hqBsCanvas);
      hqBsCtx = hqBsCanvas.getContext("2d");
    }
    return hqBsCanvas;
  }
  // 圆角矩形路径（ctx.roundRect 未普及 → 手绘；兼容旧浏览器）
  function hqRoundRect(ctx, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y); ctx.arcTo(x + w, y, x + w, y + r, r);
    ctx.lineTo(x + w, y + h - r); ctx.arcTo(x + w, y + h, x + w - r, y + h, r);
    ctx.lineTo(x + r, y + h); ctx.arcTo(x, y + h, x, y + h - r, r);
    ctx.lineTo(x, y + r); ctx.arcTo(x, y, x + r, y, r);
    ctx.closePath();
  }
  function hqDrawBs() {
    var el = $("hq_minute");
    if (!el || !hqChart) return;
    var cv = hqEnsureBsCanvas(el); if (!cv || !hqBsCtx) return;
    var W = el.clientWidth, H = el.clientHeight;
    if (!(W > 0 && H > 0)) return;
    var dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
      cv.style.width = W + "px"; cv.style.height = H + "px";
    }
    hqBsCtx.setTransform(1, 0, 0, 1, 0, 0);
    hqBsCtx.clearRect(0, 0, cv.width, cv.height);
    hqBsCtx.scale(dpr, dpr);
    hqBsCount = 0; hqBsHits = [];
    if (DEFAULTS.tools.bs === false) return;            // 工具面板「买卖点」关 → 不画
    if (!cur.trades || !cur.trades.length) return;
    var c = hqChart.JSChartContainer; if (!c) return;
    var sf = (c.Frame && c.Frame.SubFrame) ? c.Frame.SubFrame[0] : null;
    var F = sf && sf.Frame; if (!F || !F.GetXFromIndex || !F.GetYFromData) return;
    var sd = (c.SourceData && c.SourceData.Data) ? c.SourceData.Data : null;
    if (!sd || !sd.length) return;
    // 2026-10-14：分时是**单日**语义，cur.trades 是 60 天窗口 → 必须按当日过滤。
    //   不过滤会把多天同一时刻的成交叠画在同一坐标上（假信号）。日期取 payload.date
    //   （= hqDate，即当前分时展示日）；拿不到日期则退回不过滤（宁多画不丢点）。
    var dayOf = hqPayload && hqPayload.date ? String(hqPayload.date).replace(/\D/g, "").slice(0, 8) : null;
    // 2026-10-14 关键换算（主人报「标记偏移太多、跑到副图里」根因）：
    //   HQChart 的 Frame 坐标是**设备像素**——实测 GetBottom()=319.15 = 776(canvas 设备高) − 456.85，
    //   与 canvas.height=776 同系；而本 canvas 用 CSS px 绘制（scale(dpr) 后）。
    //   不除 dpr 会把标记整体放大 1.25 倍 → 纵向偏下掉进成交量副图。
    var inv = 1 / dpr;
    var paneTop = ((F.ChartBorder && F.ChartBorder.GetTop) ? F.ChartBorder.GetTop() : 0) * inv;
    var paneBottom = ((F.ChartBorder && F.ChartBorder.GetBottom) ? F.ChartBorder.GetBottom() : H) * inv;
    var paneLeft = ((F.ChartBorder && F.ChartBorder.GetLeft) ? F.ChartBorder.GetLeft() : 0) * inv;
    var paneRight = ((F.ChartBorder && F.ChartBorder.GetRight) ? F.ChartBorder.GetRight() : W) * inv;
    var idxByHm = {};
    for (var i = 0; i < sd.length; i++) {
      var hm = String(sd[i].Time || "").slice(0, 4);
      if (hm) idxByHm[hm] = i;
    }
    function pickIndex(hm) {
      if (idxByHm[hm] != null) return idxByHm[hm];
      var best = -1;
      for (var k = 0; k < sd.length; k++) {
        var t = String(sd[k].Time || "").slice(0, 4);
        if (t && t <= hm) best = k; else if (t > hm) break;
      }
      // 早于首根的时刻（开盘集合竞价 09:15-09:25 / 09:30 整）：回退到首根，不丢点
      if (best < 0) {
        var f0 = String(sd[0].Time || "").slice(0, 4);
        if (f0 && hm < f0) best = 0;
      }
      return best;
    }
    // 2026-10-14（主人指正样式）：标记改**实心圆角标签**（红底 B / 绿底 S + 白字），
    //   对齐日/周弹窗与参考图；纸面=半透明底、实盘=不透明底（保留原「虚实」区分语义）。
    var bw = 18, bh = 16, br = 4;
    hqBsCtx.font = "bold 11px sans-serif";
    hqBsCtx.textAlign = "center"; hqBsCtx.textBaseline = "middle";
    for (var ti = 0; ti < cur.trades.length; ti++) {
      var pt = cur.trades[ti]; if (!pt) continue;
      var side = String(pt.side || "").toUpperCase();
      if (side !== "BUY" && side !== "SELL") continue;
      var price = Number(pt.price); if (!isFinite(price) || price <= 0) continue;
      if (dayOf) {
        var pd8 = String(pt.date || "").replace(/\D/g, "").slice(0, 8);
        if (pd8 !== dayOf) continue;                     // 非当日成交 → 不画（单日语义）
      }
      var hm2 = String(pt.t || "").replace(/\D/g, "").slice(0, 4);
      if (hm2.length < 4) continue;
      var ix = pickIndex(hm2); if (ix < 0) continue;
      // Frame 坐标是设备像素 → 除 dpr 转 CSS px（与 canvas 绘制坐标系一致）
      var x = F.GetXFromIndex(ix) * inv, y = F.GetYFromData(price) * inv;
      if (x == null || y == null || !isFinite(x) || !isFinite(y)) continue;
      var isBuy = (side === "BUY");
      var color = isBuy ? (pal.up || "#ff5b5b") : (pal.down || "#35c97f");
      // 偏移量：半个框高 + 2px 间隙（紧贴价格点但不压价格线，对齐参考图口径）
      var off = bh / 2 + 2;
      var cy = isBuy ? y + off : y - off;
      // 边界钳制：按**框边缘**（非中心）钳到主图区内——价格贴顶/贴底或时刻落在首/末根时，
      //   框不能越出主图窗（越界会落到成交量/指标窗或坐标轴上，误导读数）。
      cy = Math.min(paneBottom - bh / 2 - 1, Math.max(paneTop + bh / 2 + 1, cy));
      var cx = Math.min(paneRight - bw / 2 - 1, Math.max(paneLeft + bw / 2 + 1, x));
      var bx = cx - bw / 2, by = cy - bh / 2;
      hqBsCtx.globalAlpha = (String(pt.mode || "") === "paper") ? 0.78 : 1;   // 纸面=半透、实盘=不透明
      hqBsCtx.fillStyle = color;
      hqRoundRect(hqBsCtx, bx, by, bw, bh, br); hqBsCtx.fill();
      hqBsCtx.globalAlpha = 1;
      hqBsCtx.fillStyle = "#fff";
      hqBsCtx.fillText(isBuy ? "B" : "S", cx, cy + 0.5);
      hqBsHits.push({ x: bx, y: by, w: bw, h: bh, pt: pt, side: side });
      hqBsCount++;
    }
  }

  // 调试探针（2026-10-21）：主图 Frame 的坐标几何原始值（价格轴标定用，不参与业务）
  function hqFrameProbe() {
    var c = hqChart && hqChart.JSChartContainer;
    if (!c) return null;
    var sf = (c.Frame && c.Frame.SubFrame) ? c.Frame.SubFrame[0] : null;
    var F = sf && sf.Frame;
    if (!F) return null;
    var out = { border: {}, ys: [], frame: {} };
    try {
      out.border = {
        top: F.ChartBorder && F.ChartBorder.GetTop && F.ChartBorder.GetTop(),
        bottom: F.ChartBorder && F.ChartBorder.GetBottom && F.ChartBorder.GetBottom(),
        left: F.ChartBorder && F.ChartBorder.GetLeft && F.ChartBorder.GetLeft(),
        right: F.ChartBorder && F.ChartBorder.GetRight && F.ChartBorder.GetRight()
      };
    } catch (e) {}
    [11.0, 11.3, 11.5, 11.7].forEach(function (p) {
      out.ys.push([p, (typeof F.GetYFromData === "function") ? F.GetYFromData(p) : null]);
    });
    try {
      out.frame = { top: F.Top, bottom: F.Bottom, height: F.Height,
                    max: F.MaxValue, min: F.MinValue, dataWidth: F.DataWidth };
      out.keys = Object.keys(F).filter(function (k) {
        return /max|min|top|bottom|height|value/i.test(k);
      }).slice(0, 24);
    } catch (e) {}
    try {
      var sd = c.SourceData && c.SourceData.Data;
      if (sd && sd.length) {
        var hi = -1e18, lo = 1e18;
        for (var i = 0; i < sd.length; i++) {
          var v = Number(sd[i].Close);
          if (isFinite(v) && v > 0) { hi = Math.max(hi, v); lo = Math.min(lo, v); }
        }
        out.dataRange = { hi: hi, lo: lo, n: sd.length };
      }
    } catch (e) {}
    return out;
  }

  // 2026-10-21 下单模块：蜡烛图（日/周/分钟）鼠标 Y → 价格。
  //   用 lightweight-charts 主序列自带换算；不在主图窗内（成交量/指标副图）标 outside。
  function lcPriceAtY(clientY) {
    var wrap = $("klineChart");
    if (!wrap || !chart || !sCandle) return null;
    var rect = wrap.getBoundingClientRect();
    if (!rect || !(rect.height > 0)) return null;
    var y = clientY - rect.top;
    var h0 = 0;
    try {
      var panes = chart.panes() || [];
      if (panes[0] && panes[0].getHeight) h0 = Number(panes[0].getHeight()) || 0;
    } catch (e) { h0 = 0; }
    var price = sCandle.coordinateToPrice(y);
    if (price == null || !isFinite(price) || price <= 0) return null;
    var outside = !(h0 > 0) || y < 0 || y > h0;
    return { price: price, outside: outside };
  }

  // 2026-10-21 下单模块：鼠标 Y → 主图价格（供右键下单预填）。
  //   原理：HQChart 主图 Frame.GetYFromData 是价格→设备像素的线性映射，取两点反解斜率即可；
  //   返回 {price, outside}：outside=true 表示光标不在主图窗内（成交量/指标副图/轴区）。
  //   拿不到实例/坐标时返回 null（调用方置灰价格项，不编造价格）。
  function hqPriceAtY(clientY) {
    var el = $("hq_minute");
    if (!el || !hqChart || !hqChart.JSChartContainer) return null;
    var c = hqChart.JSChartContainer;
    var sf = (c.Frame && c.Frame.SubFrame) ? c.Frame.SubFrame[0] : null;
    var F = sf && sf.Frame;
    if (!F || typeof F.GetYFromData !== "function") return null;
    var rect = el.getBoundingClientRect();
    if (!rect || !(rect.height > 0)) return null;
    var dpr = window.devicePixelRatio || 1;
    var yDev = (clientY - rect.top) * dpr;          // 库坐标=设备像素（见 hqDrawBs 同口径换算）
    // 标定必须用**图内真实价格**：GetYFromData 对超出窗体的价格会钳到边界，拿 10/20 这种
    // 窗外价标定会得到荒谬的斜率（实测 20.9 → 2.2 跳变）。取当日数据的最高/最低两根做基准。
    var hi = -1e18, lo = 1e18;
    try {
      var sd = c.SourceData && c.SourceData.Data;
      if (sd && sd.length) {
        for (var i = 0; i < sd.length; i++) {
          var v = Number(sd[i].Close);
          if (isFinite(v) && v > 0) { if (v > hi) hi = v; if (v < lo) lo = v; }
        }
      }
    } catch (e) {}
    if (!(hi > lo)) return null;                    // 单点/无数据：不编价格
    var yHi = F.GetYFromData(hi), yLo = F.GetYFromData(lo);
    if (yHi == null || yLo == null || !isFinite(yHi) || !isFinite(yLo)) return null;
    if (Math.abs(yLo - yHi) < 1e-6) return null;
    var price = hi + (yDev - yHi) * (lo - hi) / (yLo - yHi);
    if (!isFinite(price) || price <= 0) return null;
    var top = (F.ChartBorder && F.ChartBorder.GetTop) ? F.ChartBorder.GetTop() : 0;
    var bottom = (F.ChartBorder && F.ChartBorder.GetBottom) ? F.ChartBorder.GetBottom() : 0;
    var outside = !!(bottom > top && (yDev < top - 1 || yDev > bottom + 1));
    return { price: price, outside: outside };
  }

  // 销毁：停轮询 → ChartDestroy → 摘自建 ResizeObserver → 清 canvas（库不摘，必须自己清）
  //   幂等且廉价：日/周/分钟档每次 draw()（含 30s 轮询）都会调 hqHide→本函数，
  //   无实例/无观察器时直接返回，不做任何 DOM 写。
  function hqDestroyChart() {
    var hadChart = !!(hqChart || hqResizeObs);
    if (hqResizeObs) { try { hqResizeObs.disconnect(); } catch (e) {} hqResizeObs = null; }
    if (hqChart) {
      try { if (typeof hqChart.StopAutoUpdate === "function") hqChart.StopAutoUpdate(); } catch (e) {}
      try { if (typeof hqChart.ChartDestroy === "function") hqChart.ChartDestroy(); } catch (e) {}
      hqChart = null;
    }
    hqDetachTooltip();
    hqBsCanvas = null; hqBsCtx = null; hqBsCount = 0;   // 覆盖层随 el.innerHTML 清空一并失效
    hqNoAuctionEl = null;                               // 无竞价标注层随 el.innerHTML 清空一并失效
    if (hadChart) { var el = $("hq_minute"); if (el) { try { el.innerHTML = ""; } catch (e) {} } }
    hqSymbol = null; hqDate = null;
  }

  // 回日/周/分钟档：销毁 HQChart 实例、恢复 LC 容器与 LC 侧浮层。
  //   幂等：非分时态（hqVisible=false）直接返回——日/周/分钟档每次 draw()（含 30s 轮询）都会调本函数，
  //   不做「无谓的 display 写 + resizeChart」以免每次轮询都触发一次 LC applyOptions。
  function hqHide() {
    if (!hqVisible && !hqChart) return;
    hqVisible = false;
    hqDestroyChart();
    var el = $("hq_minute"); if (el) el.style.display = "none";
    var lcBox = $("klineChart"); if (lcBox) lcBox.style.display = "";
    var lg = $("kLegend"); if (lg) lg.style.display = "";   // 图例是 .kbox 绝对定位子元素，不随 LC 容器隐藏
    var ap = $("kauctionCanvas"); if (ap) ap.style.display = "none";   // 旧竞价独立画布已废弃，恒隐藏
    var cp = $("kchipCanvas"); if (cp) cp.style.display = "";            // 切回日/周线：恢复筹码 canvas（分时态被隐藏）
    // #klineChart 刚从 display:none 恢复：clientWidth/Height 在分时期间为 0，LC 可能仍持旧尺寸
    //   → 显式重测一次（LC 不会自己跟 CSS 显隐走；ResizeObserver 虽也会补，但不保证早于本次 renderDaily）。
    resizeChart();
  }

  // 分时渲染入口：显示 #hq_minute、隐藏 LC 容器、按 payload 建/刷 HQChart。
  //   返回 true=已接管渲染；false=未接管（调用方/状态行已给出原因，LC 容器保持可见不空屏）。
  function hqShow(p) {
    var el = $("hq_minute");
    if (!el) return false;                            // 模板无该容器（旧页）→ 不接管
    if (!hqReady()) { setStatus("HQChart 未加载（vendor/hqchart.umychart.min.js）"); return false; }
    hqPayload = p || {};
    var lcBox = $("klineChart");
    // 先显示容器：JSChart.Init → OnSize 要读 offsetWidth/offsetHeight，display:none 时会量到 0×0
    el.style.display = "block";
    if (lcBox) lcBox.style.display = "none";
    hqVisible = true;
    var lg = $("kLegend"); if (lg) lg.style.display = "none";
    var ap = $("kauctionCanvas"); if (ap) ap.style.display = "none";   // 旧竞价独立画布已废弃，恒隐藏
    var cp = $("kchipCanvas"); if (cp) cp.style.display = "none";       // 成交密集带仅日/周线（2026-10-13 主人拍板），分时态隐藏
    void el.offsetWidth;                              // 强制布局，确保尺寸已落定
    // 软刷（30s 轮询同票同日）：复用实例，ChangeSymbol 触发 RequestData→NetworkFilter 重喂新 payload
    if (hqChart && hqSymbol === hqPayload.code && hqDate === (hqPayload.date || null)) {
      try { hqChart.ChangeSymbol(hqPayload.code); hqDrawBs(); hqDrawNoAuctionNote(el); return true; } catch (e) { hqDestroyChart(); }
    }
    hqDestroyChart();
    hqVisible = true;                                 // hqDestroyChart 不动该标志，此处显式保持
    el.innerHTML = "";
    try {
      hqThemeResource();                             // 主配色资源（必须在 Init 之前：画笔构造时抄资源）
      hqApplyTdxAuctionStyle();                       // 必须在 JSChart.Init 之前（画笔构造时抄资源值）
      hqChart = window.JSChart.Init(el);
      hqSymbol = hqPayload.code; hqDate = hqPayload.date || null;
      hqChart.SetOption({
        Type: "分钟走势图",
        Windows: [{ Index: "MACD" }, { Index: "KDJ" }],
        Symbol: hqPayload.code,
        IsAutoUpdate: false,          // 关闭内置轮询（数据由我们按 30s 节拍喂）
        IsShowRightMenu: false,
        IsShowBeforeData: true,       // 显示集合竞价段（fields 会 push 'before'，RecvMinuteData 转 BeforeOpenData）
        Frame: [                      // 网格线开但低存在感（2026-10-13 主人要求：有网格但几乎看不见）
          { IsShowXLine: true, IsShowYLine: true },     // 主图
          { IsShowXLine: true, IsShowYLine: true },     // 成交量
          { IsShowXLine: true, IsShowYLine: true },     // MACD
          { IsShowXLine: true, IsShowYLine: true },     // KDJ
        ],
        NetworkFilter: hqNetworkFilter,
      });
      // 竞价区宽度：ExtendWidth.Left 默认 120px（150 点 → 0.8px/点，量柱糊成一块）；
      // 调宽后引擎 optionChanged → 自动重取一次数据，NetworkFilter 会再喂一遍（幂等）。
      hqChart.ShowCallAuctionData({ Left: true, Right: false }, { BeforeOpen: { Left: HQ_AUCTION_WIDTH } });
      // 买卖点覆盖层跟随库重绘（缩放/滚动/翻页/换尺寸都会触发 ON_BEFORE_DRAW）
      if (window.JSCHART_EVENT_ID && typeof hqChart.AddEventCallback === "function") {
        hqChart.AddEventCallback({ event: window.JSCHART_EVENT_ID.ON_BEFORE_DRAW, callback: function () { try { hqDrawBs(); } catch (e) {} } });
      }
    } catch (e) {
      // 初始化失败 → 回滚显示态：不把弹窗留在「空白分时面板」上，恢复 LC 容器并说明原因
      hqDestroyChart();
      hqVisible = false;
      el.style.display = "none";
      if (lcBox) lcBox.style.display = "";
      if (lg) lg.style.display = "";
      setStatus("分时渲染失败：" + e.message);
      return false;
    }
    // 自建 ResizeObserver（库的 EnableResize 不开：其观察器全库无 disconnect，销毁即泄漏）
    try {
      if (window.ResizeObserver) {
        hqResizeObs = new ResizeObserver(function () { try { if (hqChart) hqChart.OnSize(); } catch (e) {} });
        hqResizeObs.observe(el);
      }
    } catch (e) {}
    hqAttachTooltip(el);                               // 悬停 tooltip（2026-10-13 主人要求）
    hqDrawBs();                                        // 买卖点覆盖层（2026-10-14）：首绘立即画一次
    hqDrawNoAuctionNote(el);                           // 无竞价段标注（2026-10-16）
    return true;
  }

  // ================= 「该日无竞价数据」标注（2026-10-16） =================
  // 背景（主人：有历史分时就应有历史竞价）：实测竞价快照（eltdx auctions.series，协议 0x056a）
  //   只保留**滚动 ~14 个月**（逐日扫边界坐实：2025-07-22 起有、之前全空，非节假日）；
  //   而连续分时（minutes.history）可到 ~2017 年 → 两者深度不同。超窗历史日会出现
  //   「有分时、无竞价」→ 左侧竞价区空白，需如实标注原因（数据源限制，非故障/不编造）。
  // 位置：竞价区（左侧 HQ_AUCTION_WIDTH px）内水平居中、垂直靠上；pointer-events:none 不抢交互。
  function hqDrawNoAuctionNote(el) {
    el = el || $("hq_minute");
    if (!el) return;
    var hasAuc = !!(hqPayload && Array.isArray(hqPayload.auction) && hqPayload.auction.length);
    var hasCont = !!(hqPayload && Number(hqPayload.count) > 0);
    // 仅「有连续分时但无竞价」才标注（整日无数据已由 drawIntraday 守卫退回日线，不到此处）
    if (hasAuc || !hasCont) {
      if (hqNoAuctionEl && hqNoAuctionEl.parentNode) { try { hqNoAuctionEl.parentNode.removeChild(hqNoAuctionEl); } catch (e) {} }
      hqNoAuctionEl = null;
      return;
    }
    if (!hqNoAuctionEl || hqNoAuctionEl.parentNode !== el) {
      hqNoAuctionEl = document.createElement("div");
      hqNoAuctionEl.id = "hqNoAuctionNote";
      el.appendChild(hqNoAuctionEl);
    }
    // 竞价区实际宽：优先读 HQChart 引擎（ShowCallAuctionData 设的 LeftExtendWidth），
    //   读不到回退常量；无竞价时区宽可能为 0 → 给一个最小可读宽（避免标注挤在左缘）。
    var aw = HQ_AUCTION_WIDTH;
    try {
      var c = hqChart && hqChart.JSChartContainer;
      var border = c && c.Frame && c.Frame.ChartBorder;
      var lew = border ? Number(border.LeftExtendWidth) : 0;
      if (lew > 0) aw = Math.min(HQ_AUCTION_WIDTH, lew);
      else aw = Math.min(HQ_AUCTION_WIDTH, Math.max(96, Math.round(el.clientWidth * 0.28)));
    } catch (e) {}
    var dark = _isDarkTheme();
    hqNoAuctionEl.textContent = "该日无竞价数据\n（竞价快照仅回溯约 14 个月）";
    hqNoAuctionEl.style.cssText = "position:absolute;left:0;top:6px;width:" + aw + "px;"
      + "text-align:center;z-index:8;pointer-events:none;white-space:pre-line;"
      + "font-size:10px;line-height:1.5;color:" + (dark ? "rgba(210,210,215,0.55)" : "rgba(42,42,48,0.5)") + ";";
  }

  // ================= 悬停 tooltip（HTML 覆盖层，2026-10-13） =================
  // 两种面板：竞价段（左侧灰区）→ 时间/匹配价/竞价涨幅/竞价量/竞价金额/未匹配量/未匹配金额；
  //           连续段（09:30后）→ 时间/最新/涨跌/涨幅/均价/成交量/成交额。
  // 位置：竞价段→竞价区上方偏右；连续段→主图右上角。
  var hqTipEl = null;
  function hqTipTheme() {
    var dark = _isDarkTheme();
    return dark
      ? { bg: "rgba(23,30,46,0.92)", border: "rgba(255,255,255,0.12)", fg: "#d2d2d7", shadow: "rgba(0,0,0,0.4)" }
      : { bg: "rgba(255,255,255,0.95)", border: "rgba(0,0,0,0.12)", fg: "#2a2a30", shadow: "rgba(0,0,0,0.15)" };
  }
  function hqAttachTooltip(container) {
    hqDetachTooltip();
    var th = hqTipTheme();
    var tip = document.createElement("div");
    tip.id = "hqTooltip";
    tip.style.cssText = "position:absolute;z-index:10;display:none;pointer-events:none;"
      + "background:" + th.bg + ";border:1px solid " + th.border + ";border-radius:6px;"
      + "padding:8px 12px;font-size:12px;line-height:1.7;color:" + th.fg + ";"
      + "box-shadow:0 4px 12px " + th.shadow + ";white-space:nowrap;";
    container.style.position = "relative";
    container.appendChild(tip);
    hqTipEl = tip;
    container.addEventListener("mousemove", hqOnTipMove);
    container.addEventListener("mouseleave", hqOnTipLeave);
  }
  function hqDetachTooltip() {
    var el = $("hq_minute");
    if (el) { el.removeEventListener("mousemove", hqOnTipMove); el.removeEventListener("mouseleave", hqOnTipLeave); }
    if (hqTipEl && hqTipEl.parentNode) hqTipEl.parentNode.removeChild(hqTipEl);
    hqTipEl = null;
  }
  // 买卖点命中测试（2026-10-14）：坐标=容器内 CSS px，与 hqBsHits 同系。
  //   命中则返回 {pt, side}（详情 tooltip 用），未命中返回 null。
  function hqBsHitTest(x, y) {
    if (!hqBsHits || !hqBsHits.length) return null;
    var pad = 2;   // 容差（小框不好点中）
    for (var i = hqBsHits.length - 1; i >= 0; i--) {
      var h = hqBsHits[i];
      if (x >= h.x - pad && x <= h.x + h.w + pad && y >= h.y - pad && y <= h.y + h.h + pad) return h;
    }
    return null;
  }
  function hqOnTipLeave() { if (hqTipEl) hqTipEl.style.display = "none"; }

  // 2026-11-16 修（主人报「悬浮卡片里的涨幅和成交量跟实际对不上」根因）：
  //   tooltip 原来按「容器宽 − 常量竞价区宽(240)」线性估索引，等于假设
  //   「主图紧贴竞价区右边、一直铺到容器最右」。实测引擎排版是
  //   左刻度 50 + 竞价区 240 + 主图 98 + 右刻度 80（468px 容器），
  //   主图只在 x[290,388]；旧公式把 [240,468] 当主图 → 光标 11:22 算成第 100 根(11:10)，
  //   越靠右偏得越多（宽屏容器能偏 30 根以上）。改为向引擎主图 Frame 要真实几何。
  //   单位：Frame 是设备像素（与 hqDrawBs 同一口径），/dpr 转成容器 CSS px 再和光标比。
  //   拿不到几何（实例未就绪/库结构变动）→ 返回 null，调用方退回旧常量口径，不崩。
  function hqMainGeom() {
    var c = hqChart && hqChart.JSChartContainer;
    var sf = (c && c.Frame && c.Frame.SubFrame) ? c.Frame.SubFrame[0] : null;
    var F = sf && sf.Frame;
    var b = F && F.ChartBorder;
    if (!F || !b || typeof F.GetXFromIndex !== "function") return null;
    var n = (c.SourceData && c.SourceData.Data) ? c.SourceData.Data.length : 0;
    if (n < 2) return null;
    var inv = 1 / (window.devicePixelRatio || 1);
    var x0 = Number(F.GetXFromIndex(0)) * inv;
    var x1 = Number(F.GetXFromIndex(n - 1)) * inv;
    if (!isFinite(x0) || !isFinite(x1) || !(x1 > x0)) return null;
    var ext = Number(b.LeftExtendWidth || 0) * inv;
    return { x0: x0, x1: x1, n: n, ext: (isFinite(ext) && ext > 0) ? ext : 0 };
  }

  function hqOnTipMove(e) {
    if (!hqTipEl || !hqPayload) return;
    var rect = e.currentTarget.getBoundingClientRect();
    var x = e.clientX - rect.left, y = e.clientY - rect.top;
    var W = rect.width, H = rect.height;
    var auctionW = HQ_AUCTION_WIDTH;   // 竞价区宽(px)：只在引擎几何拿不到时兜底
    // 主图横向几何：mainLeft = 主图首根 x（= 竞价区右界），aucLeft = 竞价区左界。
    // 两者之间的灰色竞价段与主图分开判，判错会把竞价段算成连续段（旧代码的分界就是错的）。
    var geo = hqMainGeom();
    var mainLeft = geo ? geo.x0 : auctionW;
    var aucLeft = (geo && geo.ext > 0) ? Math.max(0, geo.x0 - geo.ext) : 0;
    var p = hqPayload;
    var yclose = Number(p.prev_close) || 0;
    var html = "";
    // 2026-10-14（主人要求）：悬停在 B/S 买卖点标记上 → 优先显示该笔成交详情
    //   （时间 / 成交价 / 成交数量），且不落到下面的分时行情 tooltip。
    var hit = hqBsHitTest(x, y);
    if (hit) {
      var q = hit.pt;
      var isB = hit.side === "BUY";
      var col = isB ? "#ff5b5b" : "#35c97f";
      var t8b = String(q.date || "").replace(/\D/g, "");
      var tb = String(q.t || "").replace(/\D/g, "");
      var timeB = t8b.length >= 8
        ? (t8b.slice(4, 6) + "/" + t8b.slice(6, 8) + " " + (tb.length >= 4 ? (tb.slice(0, 2) + ":" + tb.slice(2, 4)) : ""))
        : (tb.length >= 4 ? (tb.slice(0, 2) + ":" + tb.slice(2, 4)) : "");
      var qty = Number(q.qty) || 0;
      var amt = (q.amount != null && isFinite(Number(q.amount))) ? Number(q.amount) : null;
      html = "<b style='color:" + col + "'>" + (isB ? "买入" : "卖出") + "</b>"
        + (String(q.mode || "") === "paper" ? " <span style='color:#9aa'>（纸面）</span>" : " <span style='color:#9aa'>（实盘）</span>")
        + "<br>时间 <b>" + (timeB || "—") + "</b>"
        + "<br>成交价 <b>" + Number(q.price).toFixed(3).replace(/0+$/, "").replace(/\.$/, "") + "</b>"
        + "<br>成交数量 <b>" + (qty > 0 ? (qty + " 股") : "—") + "</b>"
        + (amt != null ? ("<br>成交额 <b>" + amt.toFixed(2) + "</b>") : "");
      hqTipEl.innerHTML = html;
      var tw = 170, th = amt != null ? 110 : 92;
      var tx = x + 16, ty = y + 16;
      if (tx + tw > W) tx = x - tw - 8;
      if (ty + th > H) ty = y - th - 8;
      hqTipEl.style.left = tx + "px"; hqTipEl.style.top = ty + "px";
      hqTipEl.style.display = "block";
      return;
    }
    if (x >= aucLeft && x < mainLeft && p.auction && p.auction.length) {
      // ===== 竞价段 =====
      var auc = p.auction;
      var aucW = mainLeft - aucLeft;
      if (!(aucW > 0)) aucW = auctionW;
      var idx = Math.round((x - aucLeft) / aucW * (auc.length - 1));
      if (idx < 0) idx = 0; if (idx >= auc.length) idx = auc.length - 1;
      var a = auc[idx];
      var t8 = String(a.t || "").replace(/\D/g, "");
      var timeStr = t8.length >= 14 ? (t8.slice(8,10) + ":" + t8.slice(10,12) + ":" + t8.slice(12,14)) : (t8.slice(0,2) + ":" + t8.slice(2,4));
      var price = Number(a.price) || 0;
      var chg = yclose > 0 ? (price - yclose) : 0;
      var pct = yclose > 0 ? (chg / yclose * 100) : 0;
      var matched = Number(a.matched != null ? a.matched : a.volume) || 0;
      var unmatched = Number(a.unmatched) || 0;
      var amount = Number(a.amount) || 0;
      var umAmount = unmatched * price;
      var pctColor = pct > 0 ? "#e53935" : (pct < 0 ? "#1976d2" : "#d2d2d7");
      html = "<b style='color:#4da3ff'>" + timeStr + "</b>"
        + " 匹配价 <b>" + price.toFixed(2) + "</b>"
        + " 竞价涨幅 <b style='color:" + pctColor + "'>" + (pct > 0 ? "+" : "") + pct.toFixed(2) + "%</b><br>"
        + "竞价量 <b>" + fmtVol(matched) + "</b>"
        + " 竞价金额 <b>" + fmtAmt(amount) + "</b><br>"
        + "未匹配量 <b>" + fmtVol(unmatched) + "</b>"
        + " 未匹配金额 <b>" + fmtAmt(umAmount) + "</b>";
      // 位置：跟随光标偏右下，防出右边界
      var tipW = 280, tipH = 80;
      var tx = x + 16, ty = y + 16;
      if (tx + tipW > W) tx = x - tipW - 8;
      if (ty + tipH > H) ty = y - tipH - 8;
      hqTipEl.style.left = tx + "px";
      hqTipEl.style.top = ty + "px";
    } else if (x >= mainLeft && p.points && p.points.length) {
      // ===== 连续段 =====
      var pts = p.points;
      var idx2;
      if (geo) {
        // 引擎几何反解：光标 x → 主图第几根（0=首根 09:30，n-1=末根 15:00）
        idx2 = Math.round((x - geo.x0) / (geo.x1 - geo.x0) * (geo.n - 1));
        if (geo.n !== pts.length && geo.n > 1) {
          idx2 = Math.round(idx2 * (pts.length - 1) / (geo.n - 1));
        }
      } else {
        var contW = W - auctionW;
        var contX = x - auctionW;
        idx2 = Math.round(contX / contW * (pts.length - 1));
      }
      if (idx2 < 0) idx2 = 0; if (idx2 >= pts.length) idx2 = pts.length - 1;
      var pt = pts[idx2];
      // 时间：索引修准后与横轴一致（2026-10-21 曾因索引算错把时间藏掉，本次修根后加回）
      var hm = String(pt.t || "").replace(/\D/g, "");
      var hmStr = hm.length >= 4 ? (hm.slice(0, 2) + ":" + hm.slice(2, 4)) : "";
      var close = Number(pt.close) || 0;
      var avg = Number(pt.avg) || 0;
      var vol = Number(pt.volume) || 0;
      var amt = Number(pt.amount) || 0;
      var chg2 = yclose > 0 ? (close - yclose) : 0;
      var pct2 = yclose > 0 ? (chg2 / yclose * 100) : 0;
      var pctColor2 = pct2 > 0 ? "#e53935" : (pct2 < 0 ? "#1976d2" : "#d2d2d7");
      html = (hmStr ? "<b style='color:#4da3ff'>" + hmStr + "</b> " : "")
        + "最新 <b>" + close.toFixed(2) + "</b>"
        + " 涨跌 <b style='color:" + pctColor2 + "'>" + (chg2 > 0 ? "+" : "") + chg2.toFixed(2) + "</b>"
        + " 涨幅 <b style='color:" + pctColor2 + "'>" + (pct2 > 0 ? "+" : "") + pct2.toFixed(2) + "%</b><br>"
        + "均价 <b>" + (avg > 0 ? avg.toFixed(2) : "—") + "</b><br>"
        + "成交量 <b>" + fmtVol(vol) + "</b>"
        + " 成交额 <b>" + fmtAmt(amt) + "</b>";
      // 位置：跟随光标偏右下，防出右边界
      var tipW2 = 280, tipH2 = 100;
      var tx2 = x + 16, ty2 = y + 16;
      if (tx2 + tipW2 > W) tx2 = x - tipW2 - 8;
      if (ty2 + tipH2 > H) ty2 = y - tipH2 - 8;
      hqTipEl.style.left = tx2 + "px";
      hqTipEl.style.top = ty2 + "px";
    }
    if (html) { hqTipEl.innerHTML = html; hqTipEl.style.display = "block"; }
    else { hqTipEl.style.display = "none"; }
  }
  function fmtVol(v) { if (!v || v <= 0) return "0手"; var lots = v / 100; return lots >= 10000 ? (lots / 10000).toFixed(1) + "万手" : lots.toFixed(0) + "手"; }
  function fmtAmt(a) { if (!a || a <= 0) return "0"; return a >= 10000 ? (a / 10000).toFixed(1) + "万" : a.toFixed(0); }

  function drawIntraday(p) {
    // 2026-10-12 单日语义（主人拍板舍弃多日拖动）：payload = 单日 /api/intraday
    var date8 = (p && p.date) ? String(p.date) : null;
    var kd = intradayToKLineData(p, date8);
    var d8cn = date8 ? (date8.slice(0, 4) + "-" + date8.slice(4, 6) + "-" + date8.slice(6, 8)) : "当日";
    // 2026-10-16 修（主人报「很久之前分时线没有 / 竞价卡尺怪且出现负值」）：连续分时点为空时
    //   **只有竞价段的半截图不画**。根因：竞价段与连续分时来自不同深度的接口——竞价段
    //   （eltdx auctions.series）回溯 ~14 个月，而连续分时若只靠 eltdx bars（1m 滚动 ~100 交易日）
    //   更浅；主图无连续价格区间时，HQChart 竞价白点线单独渲染会使 Y 轴自动缩放出现对称负值。
    //   现已接 eltdx minutes.history（深至 ~2017 年）；本守卫仅兜「超出数据源范围/传输失败」。
    var hasCont = Number(p && p.count) > 0;
    if (!kd.length || !hasCont) {
      setStatus("分时：" + d8cn + (kd.length ? " 无分钟数据（该日仅有集合竞价；连续分时超出数据源范围）" : " 无数据（非交易日/停牌/数据源不可达）") + "｜已退回日线");
      cur.period = "d"; cur.intradayDate = null;
      hqHide();   // 无数据退回日线：HQChart 容器/实例一并收起（防残留在日线上）
      document.querySelectorAll("#klineModal button[data-period]").forEach(function (b) { b.classList.toggle("on", b.dataset.period === "d"); });
      setIntradayMain(false); load(true); return;
    }
    // ---- 2026-10-13 分时渲染交 HQChart（LC 侧只留状态行所需的最小状态） ----
    //   · 不再调 setIntradayMain(true)：那会建 LC 的 sPrice/sAvg 并把时间轴换成 1m 点——
    //     现在分时整体由 #hq_minute 承载，LC 容器隐藏，建这些 series 纯属无用残留。
    //   · setIntradayMain(false) 兜底：确保 LC 侧无分时残留（从旧路径切来时可能已建过）。
    setIntradayMain(false);
    hideTip(); renderXLabel(null);
    // 日/周蜡烛的查找表已失效（分时不再往 LC 塞点）→ 清掉，防残留旧日期的悬停命中
    barsByLcTime = {}; idxByLcTime = {};
    lastKd = kd;                       // 状态行（renderIntradayStatus）取「点数/最新价」用
    lastIntradayCount = kd.length;
    // 单日语义：meta 直接取 payload（昨收/竞价撮合价/竞价额），状态行带竞价信息
    var auc = (p && Array.isArray(p.auction)) ? p.auction : [];
    var aucLast = auc.length ? auc[auc.length - 1] : null;
    cur.intradayMeta = { end: date8, prevClose: (p && p.prev_close != null) ? p.prev_close : null, stale: !!(p && p.stale), auction: auc, auctionClose: aucLast ? aucLast.price : null, source: (p && p.source) || null };
    // 先出状态行（HQChart 初始化/取数在下一帧，状态行不等它）
    renderIntradayStatus();
    // hqShow 返回 false 时它已写好失败原因（不覆盖）；成功则保留上面的分时状态行
    try { hqShow(p); } catch (e) { setStatus("分时渲染失败：" + e.message); }
    // 引擎侧回读（硬验证）：看库自己解析出了什么（before Ver2 / VolMax / 左延伸宽）
    setTimeout(function () { hqVerifyEngine(); }, 800);
  }

  // 引擎侧回读（硬验证）：不只看「喂了什么」，看库解析出了什么。
  //   RecvMinuteData → this.BeforeOpenData（Ver2 分支产出 Data[]/VolMax/VolMin/TotalCount）。
  //   失败不抛（回读是自检，不阻断渲染）；结果供 __lc().hqState() 调试探针取用。
  var hqLastProbe = null;
  function hqVerifyEngine() {
    try {
      var c = hqChart && hqChart.JSChartContainer;
      if (!c) { hqLastProbe = { err: "JSChartContainer 不可达" }; return; }
      var bd = c.BeforeOpenData;
      var n = (bd && bd.Data) ? bd.Data.length : 0;
      var nPrice = 0, nVol0 = 0, nVol1 = 0;
      if (bd && bd.Data) {
        bd.Data.forEach(function (it) {
          if (it && typeof it.Price === "number") nPrice++;
          if (it && it.Vol && it.Vol[0] > 0) nVol0++;
          if (it && it.Vol && it.Vol[1] > 0) nVol1++;
        });
      }
      var border = c.Frame && c.Frame.ChartBorder;
      hqLastProbe = {
        isBeforeData: c.IsBeforeData, ver: bd ? bd.Ver : null, totalCount: bd ? bd.TotalCount : null,
        data: n, pricePoints: nPrice, vol0: nVol0, vol1: nVol1,
        volMax: bd ? bd.VolMax : null, leftExtendWidth: border ? border.LeftExtendWidth : null,
        minutePoints: c.SourceData && c.SourceData.Data ? c.SourceData.Data.length : 0,
      };
    } catch (e) { hqLastProbe = { err: e.message }; }
  }
  function renderIntradayStatus() {
    var meta = cur.intradayMeta || {};
    var endDay = meta.end ? String(meta.end) : null;
    var dateCn = endDay ? (endDay.slice(0, 4) + "-" + endDay.slice(4, 6) + "-" + endDay.slice(6, 8)) : "当日";
    var isToday = !endDay || endDay === tsToDate8(Date.now());
    var kd = lastKd || [];
    var parts = [(isToday ? "今日分时" : dateCn + " 分时") + " · 前复权"];
    parts.push(kd.length + " 点");
    if (meta.prevClose != null) parts.push("昨收 " + meta.prevClose);
    if (meta.auctionClose != null) parts.push("竞价 " + meta.auctionClose);
    if (kd.length) parts.push("最新 " + kd[kd.length - 1].close);
    if (meta.stale) parts.push("⚠ 数据可能不新鲜（stale）");
    var isLive = isToday && kd.length && (function () { var d = new Date(); var hm = ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); return (hm >= "09:15" && hm <= "15:00"); })();
    if (isLive) parts.push("实时");
    setStatus(parts.join(" ｜ "));
  }
  function applyDefaultVisibleBars(n) {
    if (!chart || !n) return;
    // 2026-10-30（主人：默认根数任意填）：不再限 60/120/240，5~2000 的整数都认，缺省 60。
    var vb = 60;
    try { var v = parseInt(localStorage.getItem("kline_visible_bars_v1"), 10); if (isFinite(v) && v >= 5 && v <= 2000) vb = v; } catch (e) {}
    applyView(cur.period, Math.max(0, n - vb), n + 3, n);
  }
  // ---- 日/周「加载更早」（B3 2026-10-06）：左拖到最左 → before 游标取更早页 → 合并去重 → 视口 +k 补偿 ----
  // 分时预取：按「视口移动方向 + 提前量」预加载（旧版只在拖到端点才触发 → 卡顿）
  var _lastRange = null;
  // 各周期独立视口（解耦：日/周/分时的缩放与拖动互不影响；切回时各自还原）
  var _view = {}, _viewLock = null, _switchPending = false, _applyLog = [], _lockSeq = 0;
  function viewN() { return (cur.period === "t") ? lastIntradayCount : lastBars.length; }
  function captureView() {
    if (!chart) return;
    try {
      var ts = chart.timeScale(), lr = ts.getVisibleLogicalRange();
      if (lr && isFinite(lr.from) && isFinite(lr.to)) _view[cur.period] = { from: lr.from, to: lr.to, n: viewN(), code: cur.code };
    } catch (e) {}
  }
  // LC 的 setVisibleLogicalRange 要等下一帧才落定；且 setData 后 LC 还会在后续帧把
  // 「上一周期的可见时间范围」还原回去（切周期时就会继承上一周期的缩放）→ 立即设 + 连补几帧 +
  // 切周期时额外上短时视口锁（被还原就拉回），并压住瞬时视口触发的误加载。
  function setRangeRaw(from, to) {
    try { _applyLog.push([Date.now(), +from, +to]); if (_applyLog.length > 60) _applyLog.shift(); } catch (e) {}
    try { chart.timeScale().setVisibleLogicalRange({ from: from, to: to }); } catch (e) {}
  }
  function applyRange(from, to, lock) {
    setRangeRaw(from, to);
    if (lock) {
      var myId = ++_lockSeq;
      _viewLock = { id: myId, from: from, to: to, until: Date.now() + 3500 };
      _suppressRange = Math.max(_suppressRange, Date.now() + 3500);
      // 切周期后 3.5s 内持续校正：抵消 LC 在 setData/resize 后对可见范围的还原，稳定后再收手
      var deadline = _viewLock.until, ok = 0, iv = setInterval(function () {
        if (!_viewLock || _viewLock.id !== myId) { try { clearInterval(iv); } catch (e) {} return; }   // 被新锁顶掉
        var lr = null; try { lr = chart.timeScale().getVisibleLogicalRange(); } catch (e) {}
        if (lr && Math.abs(lr.from - from) < 0.6 && Math.abs(lr.to - to) < 0.6) ok++;
        else { ok = 0; setRangeRaw(from, to); }
        if (ok >= 8 || Date.now() > deadline) { try { clearInterval(iv); } catch (e) {} if (_viewLock && _viewLock.id === myId) _viewLock = null; }
      }, 120);
      return;
    }
    try {
      window.requestAnimationFrame(function () {
        setRangeRaw(from, to);
        window.requestAnimationFrame(function () { setRangeRaw(from, to); });
      });
    } catch (e) {}
    try { setTimeout(function () { setRangeRaw(from, to); }, 150); } catch (e) {}
  }
  // 锁定期内：把视口拉回目标（抵消 LC 后续帧的还原），并返回 true 以跳过懒加载/捕获
  function enforceViewLock(range) {
    if (!_viewLock) return false;
    if (Date.now() > _viewLock.until) { _viewLock = null; return false; }
    if (!range || typeof range.from !== "number" || typeof range.to !== "number") return false;
    if (Math.abs(range.from - _viewLock.from) < 0.6 && Math.abs(range.to - _viewLock.to) < 0.6) return false;
    setRangeRaw(_viewLock.from, _viewLock.to);
    return true;
  }
  function applyView(p, defFrom, defTo, n) {
    if (!chart) return;
    var lock = _switchPending; _switchPending = false;
    var v = _view[p];
    var from = null, to = null;
    // 2026-10-07：除 n 外再比对 code——不同股票即使根数相同（都是 240）也不得继承对方视口
    if (v && v.n === n && v.code === cur.code && isFinite(v.from) && isFinite(v.to)) { from = v.from; to = v.to; }
    else if (defFrom != null && defTo != null) { from = defFrom; to = defTo; }
    if (from == null) return;
    applyRange(from, to, lock);
  }
  function onRangeChange(range) {
    if (typeof renderLegend === "function") { try { renderLegend(); } catch (e) {} }   // LC 布局晚于渲染 → 兜底重排图例
    var prev = _lastRange;
    if (range && typeof range.from === "number" && typeof range.to === "number") _lastRange = { from: range.from, to: range.to };
    if (enforceViewLock(range)) return;        // 切周期锁定期：拉回目标视口，且不触发懒加载
    if (Date.now() < _suppressRange) return;   // 程序化重绘窗口内不触发懒加载（防死循环）；基线已更新
    captureView();                             // 跟踪用户当前视口（各周期独立，刷新/切回不丢）
    if (cur.period === "t") return;   // 2026-10-12 分时单日语义：无多日拖动，仅软刷（30s 轮询 load(false)）
    // 2026-10-12：放行周期由 d|w 扩到「日/周 + 全部分钟档」（isCandlePeriod）。
    //   分钟档复用同一 before 游标语义（后端 2026-10-12 已通：响应带 has_more/next_before）；
    //   earliest 取末 8 位日期即可——分钟根 t 形如 "20261012 14:45"，slice(0,8) 仍是日期。
    if (!isCandlePeriod(cur.period)) return;
    if (loadingMore || !moreLeft) return;
    if (!range || typeof range.from !== "number") return;
    // 2026-10-17 预取（对齐 touzikexue：
    //   对方逻辑 = 左端索引 < 可见根数×2（不足两屏）就触发；本处再给 120 根下限。
    //   ⇒ 用户还没拖到边界，下一页已在路上，拖到底不掉帧、不出「加载中」。
    var vis = (typeof range.to === "number") ? Math.max(1, range.to - range.from) : VISIBLE_BARS;
    var preload = Math.max(120, Math.floor(vis * 2));
    if (range.from < preload) loadMoreLeft(true);
  }
  // 2026-11-07（标注 N87）：活跃市值 / 主力资金有数据边界（stock_amv 约 2 年、L2 约 3 年）。
  //   往前翻页越过边界时副图线会停——在状态栏明确标出「仅最近 N 根」，不让它无声断掉。
  //   口径：活跃市值看 lastBars 尾部连续非空段；主力资金看 mfByDay 在 lastBars 范围内的覆盖天数。
  function dataBoundNote() {
    var n = lastBars.length;
    if (!n) return "";
    var i = n - 1;
    while (i >= 0 && lastBars[i].amv != null) i--;
    var amvCnt = n - 1 - i;
    var mfCnt = 0;
    for (var q = 0; q < n; q++) {
      var d8 = String(lastBars[q].t).replace(/\D/g, "").slice(0, 8);
      if (d8 && mfByDay[d8]) mfCnt++;
    }
    var parts = [];
    if (amvCnt > 0 && amvCnt < n) parts.push("活跃市值仅最近 " + amvCnt + " 根");
    if (mfCnt > 0 && mfCnt < n) parts.push("主力资金仅最近 " + mfCnt + " 天");
    return parts.length ? (" ｜ " + parts.join(" · ") + "（更早段无数据）") : "";
  }
  function loadMoreLeft(silent) {
    if (!isCandlePeriod(cur.period) || loadingMore || !moreLeft || !lastBars.length) return;
    var earliest = String(lastBars[0].t).replace(/\D/g, "").slice(0, 8);
    if (earliest.length !== 8) return;
    var codeAt = cur.code, periodAt = cur.period;
    loadingMore = true;
    var vr = null; try { vr = chart.timeScale().getVisibleLogicalRange(); } catch (e) {}
    if (!silent) setStatus("加载更早…");
    fetch("/api/kline/" + encodeURIComponent(codeAt) + "?period=" + periodAt + "&limit=" + FETCH_LIMIT + "&before=" + earliest + (periodAt === "d" ? ("&mf_lookback=" + (DEFAULTS.sub.mfLookback || 20)) : ""))
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (p) {
        if (cur.code !== codeAt || cur.period !== periodAt) { loadingMore = false; return; }   // 切票/切周期竞态 → 丢弃
        var older = (p && Array.isArray(p.bars)) ? p.bars : [];
        var existing = {}; lastBars.forEach(function (b) { existing[String(b.t).replace(/\D/g, "").slice(0, 8)] = 1; });
        var add = older.filter(function (b) { var d8 = String(b.t).replace(/\D/g, "").slice(0, 8); return d8 && !existing[d8]; });
        moreLeft = !!(p && p.has_more) && add.length > 0;
        loadingMore = false;
        _suppressRange = Date.now() + 600;
        if (!add.length) {   // 空页 = 数据边界（不编造）
          if (!silent) setStatus("前复权 ｜ " + lastBars.length + " 根 ｜ 已到数据边界" + dataBoundNote());
          return;
        }
        var k = add.length;
        mergeMf(p);   // 2026-10-16：更早页也带 mf，按日并入（否则旧段主力动向全空）
        lastBars = add.concat(lastBars);
        // 2026-10-12 preserve：翻页 = 头部追加，series/pane 构成不变 → 零拆建增量渲染（主人报「翻页闪一下」）
        try { renderDaily(toKLineData(lastBars), true); } catch (e) { setStatus("渲染失败：" + e.message); return; }
        if (vr && isFinite(vr.from) && isFinite(vr.to)) { try { chart.timeScale().setVisibleLogicalRange({ from: vr.from + k, to: vr.to + k }); } catch (e) {} }
        // 预取完成也更新根数（只是不写「加载更早…」与失败提示），避免状态栏根数与图不一致
        setStatus("前复权 ｜ " + lastBars.length + " 根" + (moreLeft ? " ｜ 可继续左拖加载" : " ｜ 已到数据边界") + dataBoundNote());
      })
      .catch(function (e) { loadingMore = false; if (!silent) setStatus("加载更早失败：" + e.message + "（可重试）"); });
  }
  function renderTopLeft(p) {
    var tl = $("kTopLeft"); if (!tl) return;
    var bd = (p && p.boards) || {};
    var ind = Array.isArray(bd.industry) ? bd.industry : [];
    // 2026-10-19（主人：弹出 K 线里「所属行业」也要能右键）：
    //   只给**右键**：标签挂 data-ctx="sector"（面板 _ctxResolve 的显式通道），
    //   **不挂 data-open-amv**——那样左键会开板块详情、把当前 K 线关掉（图表状态丢失）。
    //   鼠标形状用 cursor:context-menu 明示「这里右键」，不做左键可点的假象。
    var det = Array.isArray(bd.industry_detail) ? bd.industry_detail : [];
    // 2026-10-30（标注 49）：行业分 L2 / L3 两层都显示，标签前缀 L2·/L3· 便于区分；
    //   没有 L3 映射的票（如 600519 白酒）就只出 L2，不拿 L2 顶替。
    var ind3 = Array.isArray(bd.industry3) ? bd.industry3 : [];
    var det3 = Array.isArray(bd.industry3_detail) ? bd.industry3_detail : [];
    var byName = {};
    det.concat(det3).forEach(function (x) { if (x && x.name) byName[x.name] = x.code || ""; });
    if (!ind.length && !ind3.length) { tl.innerHTML = ""; return; }
    var ktTag = function (n, lv) {
      var c = byName[n];
      var label = lv + "·" + n;
      if (!c) return '<span class="kt-tag">' + esc(label) + "</span>";
      return '<span class="kt-tag kt-ctx" data-ctx="sector" data-code="' + esc(c) + '" data-name="' + esc(n) +
        '" title="' + esc(n) + " " + esc(c) + ' · 右键菜单">' + esc(label) + "</span>";
    };
    tl.innerHTML = '<div>行业：'
      + ind.map(function (n) { return ktTag(n, "L2"); }).join("")
      + ind3.map(function (n) { return ktTag(n, "L3"); }).join("")
      + "</div>";
  }

  // ================= 买卖点 / 成本线 / 复权事件 =================
  function applyMarkers(kd, mode, date8) {
    _lastMarkerCount = 0;
    try { if (bsMarkersApi) { bsMarkersApi.setMarkers([]); bsMarkersApi = null; } } catch (e) {}
    for (var ci = 0; ci < costLines.length; ci++) { try { sCandle.removePriceLine(costLines[ci]); } catch (e) {} }
    costLines = [];
    _priceLineIndex = {}; _ownLabels = {};   // 图线重建：自绘标签一并清空重画
    // 2026-10-21 修（主人报：拖几次成本线后标签堆成一片）：
    //   以前直接置空引用，preserve 刷新时序列没重建 → 旧 priceLine 留在图上，
    //   每刷一次多一条（同价标签纵向堆叠）。现在先真正移除再置空。
    for (var cj = 0; cj < condLineObjs.length; cj++) { try { sCandle.removePriceLine(condLineObjs[cj]); } catch (e) {} }
    condLineObjs = [];
    if (_condPrev) { try { sCandle.removePriceLine(_condPrev); } catch (e) {} }
    _condPrev = null;      // 序列重建/刷新：预览线真正移除后置空
    if (_orderPrev) { try { sCandle.removePriceLine(_orderPrev); } catch (e) {} }
    _orderPrev = null;     // 下单预览线同理
    var idx = new Map();
    for (var i = 0; i < kd.length; i++) idx.set(kd[i].timestamp, i);
    var minuteTsSet = null;
    if (mode === "minute") { minuteTsSet = new Set(); for (var mi = 0; mi < kd.length; mi++) minuteTsSet.add(kd[mi].timestamp); }
    var built = { markers: [], costLines: [] };
    try { built = buildTradeMarkers(cur.trades, { mode: mode, date8: date8, barIndexByTs: idx, minuteTsSet: minuteTsSet, pal: pal, showBS: DEFAULTS.tools.bs !== false, showCost: !!DEFAULTS.tools.cost, cost: cur.cost }); } catch (e) {}
    _lastMarkerCount = built.markers.length;
    var target = (mode === "minute" && sPrice) ? sPrice : sCandle;
    if (bsPrim) { try { target.detachPrimitive(bsPrim.prim); } catch (e) {} bsPrim = null; }
    var lcMarkers = [];
    for (var k = 0; k < built.markers.length; k++) {
      var m = built.markers[k];
      lcMarkers.push({ time: lcTime(m.timestamp), side: m.side, mode: m.mode, color: m.color, text: m.text });
    }
    if (lcMarkers.length) {
      bsPrim = makePrimitive(drawBsFrame); bsPrim.S.markers = lcMarkers; bsPrim.S.barsByTime = barsByLcTime;
      try { target.attachPrimitive(bsPrim.prim); } catch (e) { bsPrim = null; }
    }
    if (DEFAULTS.tools.cost) {
      for (var j = 0; j < built.costLines.length; j++) {
        var it = built.costLines[j];
        try { costLines.push(putPriceLine(sCandle, { price: it.price, color: it.color, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true, title: it.text })); } catch (e) {}
      }
    }
    drawCondLines();   // 止盈止损线（条件单触发价）随图形重建重画
    loadCondLines();   // 异步拿条件单（15s 节流）
  }

  // ================= 止盈止损线（2026-10-21 主人）=================
  // 数据源：/api/order/list 里本票 ACTIVE 的 stop_loss / take_profit；
  // 样式：灰色虚线 + 可调透明度（工具面板 淡/中/浓），默认不抢眼。
  // 2026-10-21：同一价格只允许一条价格线（主人：标签不要重复）+ 自绘小标签
  var _priceLineIndex = {};
  var _ownLabels = {};        // title → {price, color}
  var _labWrap = null;
  function putPriceLine(series, opts) {
    var key = String((opts && opts.key) || (opts && opts.title) || (opts && opts.price) || "");
    var old = _priceLineIndex[key];
    if (old) { try { series.removePriceLine(old); } catch (e) {} delete _priceLineIndex[key]; }
    opts.axisLabelVisible = false;          // 轴标签自己画，避免库重复/字号不可控
    var ln = series.createPriceLine(opts);
    _priceLineIndex[key] = ln;
    _ownLabels[key] = { price: Number(opts.price), color: opts.color || "#9aa4b2",
                        alert: (opts && opts.alert) || null };
    scheduleOwnLabels();
    return ln;
  }
  function dropPriceLine(series, ln) {
    if (!ln) return;
    try { series.removePriceLine(ln); } catch (e) {}
    for (var k in _priceLineIndex) { if (_priceLineIndex[k] === ln) { delete _priceLineIndex[k]; delete _ownLabels[k]; break; } }
  }
  function ensureLabWrap() {
    var el = $("klineChart");
    if (!el) return null;
    if (_labWrap && _labWrap.parentNode === el) return _labWrap;
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    _labWrap = document.createElement("div");
    _labWrap.id = "kLineLabels";
    _labWrap.style.cssText = "position:absolute;right:2px;top:0;bottom:0;width:60px;pointer-events:none;z-index:5;";
    el.appendChild(_labWrap);
    return _labWrap;
  }
  var _labRaf = 0;
  function scheduleOwnLabels() {
    if (_labRaf) return;
    _labRaf = requestAnimationFrame(function () { _labRaf = 0; renderOwnLabels(); });
  }
  function renderOwnLabels() {
    var wrap = ensureLabWrap();
    if (!wrap || !sCandle) return;
    wrap.innerHTML = "";
    Object.keys(_ownLabels).forEach(function (k) {
      var it = _ownLabels[k];
      var y = null;
      try { y = sCandle.priceToCoordinate(it.price); } catch (e) { y = null; }
      if (y == null || !isFinite(y)) return;
      var d = document.createElement("div");
      d.style.cssText = "position:absolute;right:0;top:" + Math.round(y - 8) + "px;font-size:10px;line-height:16px;" +
        "padding:0 4px;border-radius:3px;color:" + it.color + ";background:rgba(0,0,0,.35);white-space:nowrap;";
      d.textContent = it.price.toFixed(2);
      if (it.alert) {
        // 预警标记：点一下展开/收起那条预警线（2026-11-12 主人）
        var isOpen = alertLineOpen(it.alert);
        d.style.pointerEvents = "auto";
        d.style.cursor = "pointer";
        d.title = isOpen ? "点一下收起这条预警线" : "点一下展开这条预警线";
        if (isOpen) { d.style.background = "rgba(255,122,69,.3)"; d.style.outline = "1px solid " + it.color; }
        d.onclick = (function (dp) {
          return function (ev) { ev.stopPropagation(); toggleAlertLine(dp); };
        })(it.alert);
      }
      wrap.appendChild(d);
    });
  }
  var condLineObjs = [], condLineData = [], _condAt = 0, _condCode = null, _condDrawn = [];
  var _condDrag = null;
  function condLockKey(type) { return "kLineLock:" + (cur.code || "") + ":" + type; }
  function condLocked(type) {
    try { return localStorage.getItem(condLockKey(type)) === "1"; } catch (e) { return false; }
  }
  function toggleCondLock(type) {
    try { localStorage.setItem(condLockKey(type), condLocked(type) ? "0" : "1"); } catch (e) {}
    drawCondLines();
    setStatus((type === "take_profit" ? "止盈" : "止损") + "线已" + (condLocked(type) ? "锁定（拖动不会改价）" : "解锁（可拖动改价）"));
  }
  function drawCondLines() {
    for (var ci2 = 0; ci2 < condLineObjs.length; ci2++) { try { sCandle.removePriceLine(condLineObjs[ci2]); } catch (e) {} }
    condLineObjs = []; _condDrawn = [];
    if (!DEFAULTS.tools.tpsl || !sCandle || cur.period === "t") return;
    var op = Number(DEFAULTS.tools.tpslOp || 0.35);
    // 2026-10-21 主人：止盈/止损线各只画一条（取最新一条 ACTIVE），分批请去条件单里加
    var pick = {};
    condLineData.forEach(function (c) {
      var t = c && c.type;
      if (t !== "stop_loss" && t !== "take_profit") return;
      var p = c && c.trigger ? Number(c.trigger.price) : 0;
      if (!(p > 0)) return;
      var prev = pick[t];
      if (!prev || String(c.created_at || "") > String(prev.created_at || "")) pick[t] = c;
    });
    ["take_profit", "stop_loss"].forEach(function (t) {
      var c = pick[t];
      if (!c) return;
      var p = Number(c.trigger.price);
      var lk = condLocked(t);
      try {
        var ln = putPriceLine(sCandle, {
          price: p,
          color: "rgba(150,156,168," + op + ")",
          lineWidth: 1,
          lineStyle: LC.LineStyle.Dashed,
          axisLabelVisible: true,
          title: p.toFixed(2)      // 只留数字
        });
        condLineObjs.push(ln);
        _condDrawn.push({ type: t, price: p, line: ln });
      } catch (e) {}
    });
  }
  function condLineHit(clientY) {
    var wrap = $("klineChart");
    if (!wrap || !sCandle || !_condDrawn.length) return null;
    var r = wrap.getBoundingClientRect();
    var y = clientY - r.top;
    var best = null, bestD = 6;
    _condDrawn.forEach(function (it) {
      var cy = sCandle.priceToCoordinate(it.price);
      if (cy == null || !isFinite(cy)) return;
      var d = Math.abs(cy - y);
      if (d <= bestD) { bestD = d; best = it; }
    });
    return best;
  }
  function loadCondLines(force) {
    if (!DEFAULTS.tools.tpsl || !cur.code || cur.period === "t") { condLineData = []; drawCondLines(); return; }
    var now = Date.now();
    if (!force && _condCode === cur.code && now - _condAt < 15000) return;
    _condCode = cur.code; _condAt = now;
    var code = cur.code;
    fetch("/api/order/list").then(function (r) { return r.json(); }).then(function (j) {
      if (cur.code !== code) return;
      condLineData = ((j && j.conditions) || []).filter(function (c) {
        return c && c.code === code && c.status === "ACTIVE" &&
          (c.type === "stop_loss" || c.type === "take_profit");
      });
      drawCondLines();
    }).catch(function () {});
  }
  function applyAdjust(kd) {
    if (adjPrim) { try { sCandle.detachPrimitive(adjPrim.prim); } catch (e) {} adjPrim = null; }
    if (!DEFAULTS.tools.adjust || cur.period === "t" || !lastAdjEvents.length) return;
    var ev = lastAdjEvents.filter(function (e) { return barsByLcTime[e.time] != null; });
    if (!ev.length) return;
    adjPrim = makePrimitive(drawAdjust); adjPrim.S.events = ev;
    try { sCandle.attachPrimitive(adjPrim.prim); } catch (e) { adjPrim = null; }
  }
  // 复权「复」图标点击（parity）：命中→弹详情；命中带与图元绘制位置一致（主图底部带）
  // ================= 多空背景带（2026-10-07 / 2026-11-08 v2 三层多选） =================
  function bgLevels() {
    var L = (DEFAULTS.bg && DEFAULTS.bg.levels) || {};
    var out = [];
    if (L.l2) out.push("l2");
    if (L.l3) out.push("l3");
    if (L.stock) out.push("stock");
    return out;
  }
  function detachBg() { if (bgPrim && sCandle) { try { sCandle.detachPrimitive(bgPrim.prim); } catch (e) {} } bgPrim = null; }
  function bgHasData() {
    if (!bgData || !bgData.layers) return false;
    var ls = bgLevels(), i;
    for (i = 0; i < ls.length; i++) {
      var d = bgData.layers[ls[i]];
      if (d && d.code && d.items && Object.keys(d.items).length) return true;   // 无归属/无数据 → 不画
    }
    return false;
  }
  function attachBg() {
    detachBg();
    if (!sCandle || !lastKd || cur.period === "t") return;
    if (!DEFAULTS.bg.on || !bgHasData()) return;
    bgPrim = makePrimitive(drawBgBand);
    bgPrim.prim.__kbg = 1;   // 标记背景带图元（探针/调试识别；detach 时随 prim 一起移除）
    bgPrim.S.bars = lastKd;
    bgPrim.S.layers = bgData.layers;
    bgPrim.S.levels = BG_LEVELS;
    bgPrim.S.chart = chart;
    try { sCandle.attachPrimitive(bgPrim.prim); } catch (e) { bgPrim = null; }
  }
  var BG_LV_NAME = { l2: "二级", l3: "三级", stock: "个股" };
  function syncBgUI() {
    var on = !!(DEFAULTS.bg && DEFAULTS.bg.on);
    var lv = bgLevels();
    document.querySelectorAll("#kBgPanel input[name=kBgLevel]").forEach(function (x) { x.checked = lv.indexOf(x.value) >= 0; });
    var t = $("kBgToggle"); if (t) t.classList.toggle("on", on && lv.length > 0);
    var d = $("kBgDesc"); if (!d) return;
    if (!on) { d.textContent = "图层已关（点「多空」开启）"; return; }
    if (!lv.length) { d.textContent = "未选层级（右键勾选，可多选）"; return; }
    if (cur.period === "t") { d.textContent = "分时周期不显示背景带"; return; }
    if (!bgData || !bgData.layers) { d.textContent = "加载中…"; return; }
    var parts = [];
    lv.forEach(function (m) {
      var doc = bgData.layers[m];
      if (!doc) { parts.push(BG_LV_NAME[m] + "：无"); return; }
      if (!doc.code) { parts.push(BG_LV_NAME[m] + "：" + (doc.reason || "无归属")); return; }
      parts.push(BG_LV_NAME[m] + "：" + (doc.name || doc.code));
    });
    d.textContent = parts.join(" ｜ ");
  }
  function refreshBg() {
    if (!DEFAULTS.bg.on || !cur.code || cur.period === "t") { bgData = null; detachBg(); syncBgUI(); return; }
    var levels = bgLevels();
    if (!levels.length) { bgData = null; detachBg(); syncBgUI(); return; }
    var seq = ++bgReqSeq;
    syncBgUI();
    // 三层各一次请求（不合并后端接口、不造新口径源），并发拿回后一起上屏
    Promise.all(levels.map(function (m) {
      var url = "/api/kline_bg/" + encodeURIComponent(cur.code) + "?mode=" + m;
      return getJson(url).then(function (r) { return [m, r || null]; }, function () { return [m, null]; });
    })).then(function (list) {
      if (seq !== bgReqSeq) return;               // 迟到响应丢弃（切换/换股期间）
      var layers = {};
      list.forEach(function (it) { if (it[1]) layers[it[0]] = it[1]; });
      bgData = { code: cur.code, layers: layers };
      attachBg();
      syncBgUI();
      if (bgPrim && bgPrim.S.requestUpdate) { try { bgPrim.S.requestUpdate(); } catch (e) {} }
    });
  }
  function hideAdjInfo() { var b = $("kAdjInfo"); if (b) b.style.display = "none"; }
  function adjHitTest(px, py) {
    if (cur.period === "t" || !adjPrim || !adjPrim.S.events || !adjPrim.S.events.length || !chart) return null;
    var panes = chart.panes(); if (!panes.length) return null;
    var paneH = panes[0].getHeight ? panes[0].getHeight() : 0;
    if (py < paneH - 30 || py > paneH + 4) return null;
    var ts = chart.timeScale(); var best = null, bd = 1e9;
    for (var i = 0; i < adjPrim.S.events.length; i++) { var e = adjPrim.S.events[i]; var ex = ts.timeToCoordinate(e.time); if (ex == null) continue; var d = Math.abs(ex - px); if (d < bd) { bd = d; best = e; } }
    return (best && bd <= 14) ? best : null;
  }
  function showAdjInfo(e, point) {
    var box = $("kAdjInfo"); if (!box) return;
    var f2 = function (v) { return (v == null || isNaN(+v)) ? "—" : (+v).toFixed(2); };
    var ds = String(e.date || ""); var ymd = ds.slice(0, 4) + "-" + ds.slice(4, 6) + "-" + ds.slice(6, 8);
    var rows = ['<div class="kp-date">' + ymd + " 复权事件</div>"];
    rows.push('<div><span class="kp-k">类型</span> ' + esc(e.type || "—") + "</div>");
    if (e.fenhong) rows.push('<div><span class="kp-k">每10股派息</span> ' + f2(e.fenhong) + " 元</div>");
    if (e.songzhuangu) rows.push('<div><span class="kp-k">每10股送转</span> ' + f2(e.songzhuangu) + " 股</div>");
    if (e.peigu) rows.push('<div><span class="kp-k">每10股配股</span> ' + f2(e.peigu) + " 股 @ " + f2(e.peigujia) + " 元</div>");
    box.innerHTML = rows.join(""); box.style.display = "block";
    var cbox = $("klineChart"); if (!cbox) return;
    var baseL = cbox.offsetLeft, baseT = cbox.offsetTop;
    var L = baseL + point.x + 12, T = baseT + point.y - box.offsetHeight - 8; if (T < baseT + 4) T = baseT + point.y + 12;
    if (point.x + box.offsetWidth + 16 > cbox.clientWidth) L = baseL + Math.max(6, point.x - box.offsetWidth - 12);
    box.style.left = L + "px"; box.style.top = T + "px";
  }

  // ================= 悬停 tooltip（仅日/周线） =================
  var WEEK_CN = ["日", "一", "二", "三", "四", "五", "六"];
  function hideTip() { var t = $("kTip"); if (t) t.style.display = "none"; }
  // LC 的 time（UTC 秒，本地墙钟编码）→ 'YYYYMMDD'（用 getUTC* 还原本地日期）
  function lcTimeToDate8(sec) {
    if (sec == null) return null;
    var d = new Date(sec * 1000);
    if (isNaN(d.getTime())) return null;
    return "" + d.getUTCFullYear() + String(d.getUTCMonth() + 1).padStart(2, "0") + String(d.getUTCDate()).padStart(2, "0");
  }
  // 点日/周线某根 K → 切该日历史分时（parity，旧 registerCandleClick 等价）。
  //   2026-11-08 主人：「单击太容易误触，改成双击」→ 单击只处理复权图标，切分时走 dblclick 监听。
  function onChartClick(param) {
    _clickFired++;
    if (!param || param.time == null || !param.point) return;
    _clickLastTs = param.time;
    if (!cur.code) return;
    // 2026-11-05（标注 71/72）：**副图不放行**。LW 的 click 不分 pane，
    //   点成交量/MACD/KDJ 副图也会走到这里；主人明确不要「点副图进分时」。
    var _hs = paneHeightsNow();
    if (_hs && _hs.length > 1 && param.point.y >= _hs[0]) return;
    // 复权「复」图标命中（点图标看详情，不切分时）
    var ae = adjHitTest(param.point.x, param.point.y);
    if (ae) { showAdjInfo(ae, param.point); return; }
    hideAdjInfo();
  }
  // 双击切分时（2026-11-08 主人）：LC 的 subscribeClick 在双击时**只派发一次**（第二次被当 dblclick 吞），
  //   而 LC 自己的 subscribeDblClick 又被画线库拦了 —— 直接在容器上挂原生 dblclick，最底层、不依赖两边。
  var _dblBound = false;
  function bindDblClickToIntraday(host) {
    if (_dblBound || !host) return;
    _dblBound = true;
    // 挂 document 的**捕获**阶段：画线库会 stopPropagation 掉容器上的事件，只有捕获阶段拦不住。
    document.addEventListener("dblclick", function (e) {
      if (!host.contains(e.target)) return;
      if (cur.period === "t" || !cur.code) return;
      try { if (drawings && drawings.tool && drawings.tool()) return; } catch (x) {}
      var px = null;
      try { px = drawings.panePoint(e); } catch (x) { px = null; }
      if (!px) return;
      var hs = paneHeightsNow();
      if (hs && hs.length > 1 && px.y >= hs[0]) return;          // 副图不放行
      var ts = chart && chart.timeScale(); if (!ts) return;
      var t = ts.coordinateToTime(px.x);
      if (t == null) return;
      var bar = barsByLcTime[t];
      var sc = sCandle;
      if (!bar || !sc) return;
      var yHi = sc.priceToCoordinate(bar.high), yLo = sc.priceToCoordinate(bar.low);
      if (yHi == null || yLo == null) return;
      // 命中判定：落在该根 K 线 [low, high] 内（±4px 容差）
      if (!(px.y >= Math.min(yHi, yLo) - 4 && px.y <= Math.max(yHi, yLo) + 4)) return;
      var d8 = lcTimeToDate8(t);
      if (!d8) return;
      cur.clickDay8 = d8;
      cur.intradayDate = d8;
      cur.period = "t"; cur.lastFetch = 0; cur.intraday._viewSet = false;
      _switchPending = true; _suppressRange = Date.now() + 2500;
      syncPeriodUI();
      load(true);
    }, true);
  }
  function onCrosshairMove(param) {
    if (cur.period === "t") { onCrosshairMoveIntraday(param); return; }
    // 2026-10-19：右键测距拖动期间不弹 K 线 tooltip（两个浮层叠在一起，且拖动中数值一直在变）
    if (_rmDown) { hideTip(); return; }
    // 2026-10-12：分钟档同样出图例/筹码/十字线标签/tooltip（口径同日/周）→ 放行条件改 isCandlePeriod
    if (!isCandlePeriod(cur.period)) { hideTip(); redrawChipsAt(null); renderXLabel(null); return; }
    if (!param || param.time == null || !param.point) { hideTip(); updateLegendAt(null); redrawChipsAt(null); renderXLabel(null); return; }
    var idx = idxByLcTime[param.time];
    // 图例 + 筹码 + 十字线日期标签：跟「悬停列」走（不看 y）——与 tooltip 卡片解耦
    updateLegendAt(idx);
    redrawChipsAt(idx);
    renderXLabel(param);
    // tooltip 卡片：仅当光标落在该根 K 线影线（high~low）内才显示（旧弹窗/tckx 口径）
    var b = barsByLcTime[param.time];
    var sd = param.seriesData && param.seriesData.get(sCandle);
    if (!b || !sd) { hideTip(); return; }
    var yHi = sCandle.priceToCoordinate(b.high), yLo = sCandle.priceToCoordinate(b.low);
    if (yHi == null || yLo == null) { hideTip(); return; }
    var top = Math.min(yHi, yLo) - 10, bot = Math.max(yHi, yLo) + 10;
    if (param.point.y < top || param.point.y > bot) { hideTip(); return; }
    renderTipForBar(b, param.point.x, param.point.y);
  }
  // 自绘十字线日期标签（LC 自带标签不支持「周几」）：NN/MM/DD 周X；分时 → HH:MM
  //   2026-10-12：分钟档也显示 HH:MM（同日/周带日期？不——分钟根要的是时刻，故与 t 同款）。
  function renderXLabel(param) {
    var el = $("kXLabel"), cbox = $("klineChart");
    if (!el || !cbox) return;
    if (!param || param.time == null || !param.point) { el.style.display = "none"; return; }
    var p2 = function (n) { return String(n).padStart(2, "0"); };
    var txt;
    if (cur.period === "t" || isMinute(cur.period)) { var dt = new Date(param.time * 1000); txt = p2(dt.getUTCHours()) + ":" + p2(dt.getUTCMinutes()); }
    else {
      var d2 = new Date(param.time * 1000);
      var wd = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"][d2.getUTCDay()] || "";
      txt = p2(d2.getUTCFullYear() % 100) + "/" + p2(d2.getUTCMonth() + 1) + "/" + p2(d2.getUTCDate()) + (wd ? " " + wd : "");
    }
    el.textContent = txt; el.style.display = "block";
    el.style.left = (cbox.offsetLeft + param.point.x) + "px";
    el.style.top = (cbox.offsetTop + cbox.clientHeight - 19) + "px";
  }
  // 分时悬停：十字线标签（HH:MM）+ 详情小卡片（日期/时间/价格/均价/涨幅/成交额）；光标贴近价格线或均价线才出卡
  function onCrosshairMoveIntraday(param) {
    if (!param || param.time == null || !param.point) { hideTip(); renderXLabel(null); return; }
    renderXLabel(param);
    var b = barsByLcTime[param.time];
    if (!b) { hideTip(); return; }
    var y = (sPrice && b.close != null) ? sPrice.priceToCoordinate(b.close) : null;
    var ya = (sAvg && b.avg != null) ? sAvg.priceToCoordinate(b.avg) : null;
    var okY = (y != null && isFinite(y)), okA = (ya != null && isFinite(ya));
    var near = (!okY && !okA) ? true : ((okY && Math.abs(param.point.y - y) <= 24) || (okA && Math.abs(param.point.y - ya) <= 24));
    if (!near) { hideTip(); return; }
    renderTipForMinute(b, param.point.x, param.point.y);
  }
  function renderTipForMinute(b, px, py) {
    var tip = $("kTip"), box = $("klineChart");
    if (!tip || !box || !b || b.timestamp == null) { hideTip(); return; }
    var p2 = function (n) { return String(n).padStart(2, "0"); };
    var d = new Date(b.timestamp);
    var ymd = p2(d.getMonth() + 1) + "/" + p2(d.getDate());
    var wd = WEEK_CN[d.getDay()] || "";
    var hm = p2(d.getHours()) + ":" + p2(d.getMinutes());
    var pc = (b.pc != null && isFinite(b.pc)) ? b.pc : null;
    var chg = (pc != null && b.close != null) ? (b.close - pc) / pc * 100 : null;
    var f2 = function (v) { return (v == null || isNaN(+v)) ? "—" : (+v).toFixed(2); };
    var fpc = function (v) { return (v == null || isNaN(+v)) ? "—" : ((+v > 0 ? "+" : "") + (+v).toFixed(2) + "%"); };
    var famt = function (v) { if (v == null || isNaN(+v)) return "—"; v = +v; return v >= 1e8 ? (v / 1e8).toFixed(2) + "亿" : v >= 1e4 ? (v / 1e4).toFixed(0) + "万" : v.toFixed(0); };
    var cls = function (v) { return (v == null || isNaN(+v)) ? "" : (+v > 0 ? "kp-up" : (+v < 0 ? "kp-down" : "")); };
    var kk = function (lab, val, c) { return '<span><span class="kp-k">' + lab + '</span> <span class="' + (c || "") + '">' + val + "</span></span>"; };
    tip.innerHTML = '<div class="kp-date">' + ymd + " " + wd + " " + hm + "</div>" +
      '<div class="kp-row">' + kk("价格", f2(b.close), cls(chg)) + kk("均价", f2(b.avg)) + "</div>" +
      '<div class="kp-row">' + kk("涨幅", fpc(chg), cls(chg)) + kk("成交额", famt(b.amount)) + "</div>";
    tip.style.display = "block";
    var baseL = box.offsetLeft, baseT = box.offsetTop, cw = box.clientWidth, chh = box.clientHeight;
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var L = baseL + px + 16, T = baseT + py + 14;
    if (px + 16 + tw > cw - 6) L = baseL + Math.max(6, px - tw - 16);
    if (py + 14 + th > chh - 6) T = baseT + Math.max(6, py - th - 14);
    tip.style.left = L + "px"; tip.style.top = T + "px";
  }
  function renderTipForBar(b, px, py) {
    var tip = $("kTip"), box = $("klineChart");
    if (!tip || !box || !b) { hideTip(); return; }
    var t8 = String(b.t8 || "").replace(/\D/g, "");
    if (t8.length < 8) { hideTip(); return; }
    var ymd = t8.slice(2, 4) + "/" + t8.slice(4, 6) + "/" + t8.slice(6, 8);
    var wd = WEEK_CN[new Date(+t8.slice(0, 4), +t8.slice(4, 6) - 1, +t8.slice(6, 8)).getDay()];
    var f2 = function (v) { return (v == null || isNaN(+v)) ? "—" : (+v).toFixed(2); };
    var fpc = function (v) { return (v == null || isNaN(+v)) ? "—" : ((+v > 0 ? "+" : "") + (+v).toFixed(2) + "%"); };
    var fp0 = function (v) { return (v == null || isNaN(+v)) ? "—" : ((+v).toFixed(2) + "%"); };
    var cls = function (v) { return (v == null || isNaN(+v)) ? "" : (+v > 0 ? "kp-up" : (+v < 0 ? "kp-down" : "")); };
    var pc = null;
    for (var q = 0; q < lastBars.length; q++) { if (String(lastBars[q].t).replace(/\D/g, "") === t8) { if (q > 0) pc = lastBars[q - 1].c; break; } }
    var opCls = (pc == null || b.open == null) ? "" : (+b.open > +pc ? "kp-up" : (+b.open < +pc ? "kp-down" : ""));
    var kk = function (lab, val, c) { return '<span><span class="kp-k">' + lab + '</span> <span class="' + (c || "") + '">' + val + "</span></span>"; };
    // 2026-10-19：板块/概念指数无流通股本 → 换手率恒 null；此时把该格换成成交额（同格不重复、不编造）
    var toLab = "换手", toVal = fp0(b.turnover);
    if (b.turnover == null && b.amount != null && !isNaN(+b.amount)) {
      var yi = (+b.amount) / 1e8;
      toLab = "成交额"; toVal = (yi >= 100 ? yi.toFixed(0) : yi.toFixed(2)) + "亿";
    }
    tip.innerHTML = '<div class="kp-date">' + ymd + " " + wd + "</div>" +
      '<div class="kp-row">' + kk("开", f2(b.open), opCls) + kk("收", f2(b.close), cls(b.chg)) + "</div>" +
      '<div class="kp-row">' + kk("高", f2(b.high)) + kk("低", f2(b.low)) + "</div>" +
      '<div class="kp-row">' + kk(toLab, toVal) + kk("振幅", fp0(b.amp)) + "</div>" +
      '<div class="kp-row">' + kk("涨幅", fpc(b.chg), cls(b.chg)) + "</div>";
    tip.style.display = "block";
    var baseL = box.offsetLeft, baseT = box.offsetTop, cw = box.clientWidth, chh = box.clientHeight;
    var tw = tip.offsetWidth, th = tip.offsetHeight;
    var L = baseL + px + 16, T = baseT + py + 14;
    if (px + 16 + tw > cw - 6) L = baseL + Math.max(6, px - tw - 16);
    if (py + 14 + th > chh - 6) T = baseT + Math.max(6, py - th - 14);
    tip.style.left = L + "px"; tip.style.top = T + "px";
  }

  // ================= 数据加载 =================
  function getJson(u) { return fetch(u).then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }); }
  // ---- 右下角延时角标（2026-10-16 主人：只数值 + 信号图标，不加解释文字）----
  //   数据 = 主取数 URL 的**请求级实测耗时**（含取数+网络，即用户真实体感）；
  //   颜色即信号：<200ms 正常（用 dim）/ 200~800ms 琥珀 / >800ms 或失败 红。
  //   悬停 title 给源+耗时（排查用，不占视觉）。30s 轮询自然刷新 = 免费链路心跳。
  var latEl = null;
  function ensureLat() {
    if (latEl && latEl.parentNode) return latEl;
    var box = document.querySelector("#klineModal .kbox");
    if (!box) return null;
    latEl = document.createElement("div");
    latEl.id = "kLat";
    box.appendChild(latEl);
    return latEl;
  }
  function setLatency(ms, ok, source) {
    var el = ensureLat(); if (!el) return;
    var cls = "klat ";
    if (!ok || ms == null) { cls += "klat-bad"; el.textContent = "⬤ ✕"; }
    else if (ms < 200) { cls += "klat-ok"; el.textContent = "⬤ " + Math.round(ms) + "ms"; }
    else if (ms < 800) { cls += "klat-warn"; el.textContent = "⬤ " + Math.round(ms) + "ms"; }
    else { cls += "klat-bad"; el.textContent = "⬤ " + Math.round(ms) + "ms"; }
    el.className = cls;
    el.title = (source ? ("源:" + source + " ") : "") + (ms == null ? "取数失败" : Math.round(ms) + "ms");
  }
  function timedGetJson(u) {
    var t0 = Date.now();
    return getJson(u).then(function (d) {
      setLatency(Date.now() - t0, true, (d && d.source) || null);
      return d;
    }).catch(function (e) {
      setLatency(Date.now() - t0, false, null);
      throw e;
    });
  }
  function loadAdj(code) {
    return fetch("/api/kline/" + encodeURIComponent(code) + "/xdxr").then(function (r) { return r.ok ? r.json() : null; })
      .then(function (xd) {
        var ev = ((xd && xd.events) || []).map(function (e) { var t = toTs(e.date); return (t != null) ? { time: lcTime(t), date: e.date, type: e.type, fenhong: e.fenhong, songzhuangu: e.songzhuangu, peigu: e.peigu, peigujia: e.peigujia } : null; }).filter(Boolean);
        lastAdjEvents = ev;
      }).catch(function () { lastAdjEvents = []; });
  }
  // 分时实时档（2026-10-19 主人：分时要随最新成交刷）：当日 + 09:15–15:00 → 3s 节拍；其余（日/周/历史分时/盘后）30s。
  var LIVE_MS = 3000, LIVE_FROM = 915, LIVE_TO = 1501;
  function liveIntraday() {
    if (cur.period !== "t") return false;
    var d = new Date();
    var hm = d.getHours() * 100 + d.getMinutes();
    if (hm < LIVE_FROM || hm >= LIVE_TO) return false;
    var t8 = "" + d.getFullYear() + ("0" + (d.getMonth() + 1)).slice(-2) + ("0" + d.getDate()).slice(-2);
    return !cur.intradayDate || String(cur.intradayDate) === t8;
  }
  function curRefreshMs() { return liveIntraday() ? LIVE_MS : REFRESH_MS; }

  function load(force) {
    if (!cur.code) return;
    var now = Date.now();
    if (!force && now - cur.lastFetch < curRefreshMs()) return;
    cur.lastFetch = now;
    if (!ready()) { setStatus("图表库未加载（vendor/lightweight-charts.standalone.production.js）"); return; }
    setStatus("加载中…");
    var isIntraday = (cur.period === "t");
    // 实时档绕服务端 60s 缓存（/api/intraday 的 TTL）→ 每次带 refresh=1
    var rq = (cur.forceRefresh || (isIntraday && liveIntraday())) ? "&refresh=1" : "";
    cur.forceRefresh = false;
    // 2026-10-12：multi 端点随多日语义下线，分时走单日 /api/intraday（base 变量同步删除）
    // 2026-10-19：板块/概念指数无个股成交记录（/api/trades 会 400）→ 不拉买卖点；成本线也无意义
    var mkTrades = function () {
      if (cur.isIndex) { cur.trades = []; cur.cost = { paper: null, live: null }; return Promise.resolve(null); }
      return fetch("/api/trades/" + encodeURIComponent(cur.code) + "?days=" + TRADES_DAYS).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
    };
    var applyTrades = function (tr) { cur.trades = (tr && Array.isArray(tr.points)) ? tr.points : []; cur.cost = (tr && tr.cost) ? tr.cost : { paper: null, live: null }; };
    // 实时档 3s 节拍不重拉 60 天买卖点（一分钟一次足够）
    var needTrades = force || !cur._trAt || (now - cur._trAt > 60000);
    var fail = function (e) { setStatus("加载失败：" + e.message + "（" + (REFRESH_MS / 1000) + "s 后按节拍重试）"); };

    if (isIntraday) {
      // 2026-10-12 主人拍板：分时改**单日语义**——点分时按钮=最新日；点日K某根=该日；
      //   盘中当日自动实时刷新（弹窗常驻 30s 轮询 load(false) 走本分支软刷）。
      //   舍弃多日无限拖动（multi 端点/左右预取/软刷合并全下线）。
      var D = cur.intradayDate ? String(cur.intradayDate) : null;
      // 2026-10-19 修：D 为空时 rq 以 & 开头会拼成 "/api/intraday/CODE&refresh=1"（404）→ 单独补 ?
      var iUrl = "/api/intraday/" + encodeURIComponent(cur.code) + (D ? ("?date=" + D + rq) : (rq ? "?" + rq.slice(1) : ""));
      Promise.all([timedGetJson(iUrl), needTrades ? mkTrades() : Promise.resolve(null)]).then(function (res) {
        if (cur.period !== "t") return;   // 请求期守卫：切走后的迟到响应丢弃
        if (res[1]) { applyTrades(res[1]); cur._trAt = Date.now(); }
        var pp = res[0] || {};
        var shown = pp.date_fallback ? pp.date : (D || pp.date);   // 回退时以实际展示日为准
        if (pp.date && D && pp.date !== D) cur.intradayDate = pp.date;   // 锚定日无数据 → 端点回退最近日
        cur.intraday = { days: [], moreLeft: false, moreRight: false, loading: false, soft: !force, anchorDay: null, _viewSet: false, single: true };
        draw(pp);
        if (pp.date) cur.intradayMeta = cur.intradayMeta || {};   // drawIntraday 内更新 meta
      }).catch(fail);
      return;
    }
    // 2026-10-12：分钟档带锚定游标时请求 before=（锚定日+1）→ 窗口右端落在锚定日末根；
    //   无游标即最新窗口（与日/周不传 before 的语义一致）。
    var bq = (isMinute(cur.period) && cur.minuteBefore) ? ("&before=" + cur.minuteBefore) : "";
    var mq = (cur.period === "d") ? ("&mf_lookback=" + (DEFAULTS.sub.mfLookback || 20)) : "";   // 2026-10-16 主力动向回顾周期
    var kUrl = "/api/kline/" + encodeURIComponent(cur.code) + "?period=" + cur.period + "&limit=" + FETCH_LIMIT + rq + bq + mq;
    var periodAt = cur.period;   // 2026-10-13：请求期快照——快切周期时旧请求的迟到响应会拿旧周期数据画在新周期上（主人报「来回切几次后分钟线卡在加载中」根因）
    Promise.all([timedGetJson(kUrl), mkTrades(), loadAdj(cur.code)]).then(function (res) {
      if (cur.period === "t" || cur.period !== periodAt) return;
      applyTrades(res[1]);
      // 2026-10-17：软刷标记 = 非强制刷新且已有数据（30s 轮询走此路）→ draw 内部去抖 + 不重置视口
      draw(res[0], !force && lastBars.length > 0);
    }).catch(fail);
  }

  // ================= ETF → 板块映射 =================
  // 2026-10-19 主人：「左键改为打开 ETF 自身 K 线（右键里再给「打开板块详情」），跟个股一致」。
  //   原行为：左键直接跳板块详情（且无对应板块时弹提示、不给图）。现改为：
  //     左键 = 开 ETF 自身 K 线（eltdx 源实测可用，日/周/分钟/分时都有）；
  //     右键菜单 = 额外给「打开对应板块详情」入口。
  //   映射表仍保留，供右键菜单与状态行标注「对应板块」用。
  var _etfSectorMap = null;
  function _ensureEtfMap() {
    if (_etfSectorMap !== null) return;
    _etfSectorMap = {};
    fetch("/api/etf_sector_map.json").then(function (r) { return r.ok ? r.json() : null; }).then(function (d) { if (d && d.map) _etfSectorMap = d.map; }).catch(function () {});
  }
  // 供外部（右键菜单/调试）查询某码的 ETF→板块映射；未加载完成时返回 null（不编造）
  function etfSectorOf(code) {
    var m = _etfSectorMap;
    if (!m || typeof m !== "object") return null;
    var hit = m[String(code || "").trim().toUpperCase()];
    return hit || null;
  }

  // ================= 指标设置面板 =================
  // ================= 指标面板拖动排序（2026-10-16 主人：箭头 → 拖动） =================
  // 口径：拖动落位后**立即**把新顺序写回设置（sub → paneOrder / main → mainOrder），
  //   刷新/重开保持；`reconcileSubOrder/reconcileMainOrder` 只「剔未知键 + 补缺项」，
  //   不会把用户拖出来的顺序按回去。仅手柄（⠿）可起拖，勾选框/齿轮不误触。
  var _dragState = null;
  function ensureDragStyles() {
    if (document.getElementById("kIndDragStyle")) return;
    var st = document.createElement("style"); st.id = "kIndDragStyle";
    st.textContent = "#klineModal .k-panel .k-drag{cursor:grab;opacity:.45;user-select:none;padding:0 3px;font-size:0.8rem;line-height:1;flex:0 0 auto}" +
      "#klineModal .k-panel .k-drag:active{cursor:grabbing}" +
      "#klineModal .k-panel .k-drag-row.k-dragging{opacity:.4;background:var(--warn-bg);border-radius:var(--radius-sm)}" +
      "#klineModal .k-panel .k-drag-row.k-over-top{box-shadow:inset 0 2px 0 var(--accent)}" +
      "#klineModal .k-panel .k-drag-row.k-over-bot{box-shadow:inset 0 -2px 0 var(--accent)}" +
      "#klineModal .k-panel .k-tpslop{display:flex;align-items:center;gap:4px;color:var(--dim);font-size:0.66rem}" +
      "#klineModal .k-panel .k-tpslop select{border:1px solid var(--line);border-radius:4px;background:var(--card2);color:var(--fg);font-size:0.62rem;padding:0 2px;height:18px}";
    (document.head || document.documentElement).appendChild(st);
  }
  function clearDragHints(box) {
    [].forEach.call(box.children, function (w) { w.classList.remove("k-over-top", "k-over-bot", "k-dragging"); });
  }
  // 纯函数：排序数组移动（供拖动落位与 node 断言）——from 项插到 to 项的前/后（after）
  function reorderList(arr, from, insertAt) {
    var out = (arr || []).slice();
    if (from < 0 || from >= out.length) return out;
    var item = out.splice(from, 1)[0];
    out.splice(Math.max(0, Math.min(out.length, insertAt)), 0, item);
    return out;
  }
  function dropMove(arr, from, to, after) {
    var insertAt = after ? (to + 1) : to;
    if (from < insertAt) insertAt -= 1;
    return reorderList(arr, from, insertAt);
  }
  function sameOrder(a, b) {
    if (!a || !b || a.length !== b.length) return false;
    for (var i = 0; i < a.length; i++) { if (a[i] !== b[i]) return false; }
    return true;
  }
  // 拖动排序通用绑定：box 的直接子元素 = 行包裹（首子 = row）
  function bindDragSort(box, listFn, applyFn, afterFn) {
    ensureDragStyles();
    _dragState = null;
    [].forEach.call(box.children, function (wrap, i) {
      var row = wrap.firstChild; if (!row || !row.querySelector) return;
      var handle = row.querySelector(".k-drag"); if (!handle) return;
      wrap.classList.add("k-drag-row");
      handle.addEventListener("dragstart", function (e) {
        _dragState = { from: i };
        wrap.classList.add("k-dragging");
        try { e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(i)); } catch (x) {}
      });
      handle.addEventListener("dragend", function () { _dragState = null; clearDragHints(box); });
      wrap.addEventListener("dragover", function (e) {
        if (!_dragState) return;
        e.preventDefault();
        try { e.dataTransfer.dropEffect = "move"; } catch (x) {}
        var r = wrap.getBoundingClientRect();
        clearDragHints(box);
        wrap.classList.add(((e.clientY - r.top) > r.height / 2) ? "k-over-bot" : "k-over-top");
      });
      wrap.addEventListener("dragleave", function () { wrap.classList.remove("k-over-top", "k-over-bot"); });
      wrap.addEventListener("drop", function (e) {
        if (!_dragState) return;
        e.preventDefault();
        var r = wrap.getBoundingClientRect();
        var after = (e.clientY - r.top) > r.height / 2;
        var from = _dragState.from;
        var cur = listFn() || [];
        var next = dropMove(cur, from, i, after);
        _dragState = null; clearDragHints(box);
        if (!sameOrder(cur, next)) {
          applyFn(next);
          if (afterFn) { try { setTimeout(afterFn, 0); } catch (x) { afterFn(); } }
        }
      });
    });
  }
  function reconcileMainOrder() {
    var keys = MAIN_DEFS.map(function (d) { return d.key; });
    var o = DEFAULTS.main.mainOrder;
    if (!Array.isArray(o)) { DEFAULTS.main.mainOrder = keys.slice(); return; }
    var kept = o.filter(function (k) { return keys.indexOf(k) >= 0; });
    keys.forEach(function (k) { if (kept.indexOf(k) < 0) kept.push(k); });
    if (kept.length !== o.length || kept.some(function (k, i) { return k !== o[i]; })) DEFAULTS.main.mainOrder = kept;
  }
  function renderMainList() {
    var box = $("kIndMain"); if (!box) return; box.innerHTML = "";
    reconcileMainOrder();
    DEFAULTS.main.mainOrder.forEach(function (key, idx) {
      var def = MAIN_DEFS.filter(function (d) { return d.key === key; })[0]; if (!def) return;
      var cfg = DEFAULTS.main[def.key]; if (!cfg) return;
      var wrap = document.createElement("div"); wrap.style.cssText = "border-bottom:0.5px solid var(--line);padding:1px 0";
      var row = document.createElement("div"); row.style.cssText = "display:flex;align-items:center;gap:4px;font-size:0.75rem;padding:3px 0";
      row.innerHTML = '<span class="k-drag" draggable="true" title="拖动排序">⠿</span>' +
        '<label title="' + esc(def.name + "：" + def.desc) + '" style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer;white-space:nowrap;overflow:hidden"><input type="checkbox" ' + (cfg.enabled ? "checked" : "") + "> <span style=\"white-space:nowrap\">" + esc(def.name) + "</span> <span class=\"k-desc\" style=\"white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1\">" + esc(def.desc) + "</span></label><button class=\"k-mini\" title=\"参数\">⚙</button>";
      var cb = row.querySelector("input"); cb.onchange = function () { cfg.enabled = cb.checked; saveSettings(); if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); } };
      var params = document.createElement("div"); params.style.cssText = "display:none;padding:2px 0 6px 20px";
      var gear = row.querySelector(".k-mini"); gear.onclick = function () { var open = params.style.display === "block"; params.style.display = open ? "none" : "block"; if (!open) fillParams(params, def.key, cfg); };
      wrap.appendChild(row); wrap.appendChild(params); box.appendChild(wrap);
    });
    bindDragSort(box, function () { return DEFAULTS.main.mainOrder; },
      function (arr) { DEFAULTS.main.mainOrder = arr; saveSettings(); },
      function () { if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); } renderMainList(); });
  }
  function fillParams(container, key, cfg) {
    var inp = function (attrs) { return "<input " + attrs + ">"; };
    var colorIn = function (f, i, k, v) { return inp('type="color" data-f="' + f + '"' + (i != null ? ' data-i="' + i + '"' : "") + (k ? ' data-k="' + k + '"' : "") + ' value="' + v + '"'); };
    var numIn = function (f, i, v, extra) { return inp('type="number" data-f="' + f + '"' + (i != null ? ' data-i="' + i + '"' : "") + ' value="' + v + '" ' + (extra || "")); };
    var rowHTML = function (lab, inner) { return '<div class="k-row"><span style="width:56px;color:var(--dim)">' + lab + "</span>" + inner + "</div>"; };
    var html = "";
    if (key === "defaultTrend") { cfg.lines.forEach(function (l, i) { html += rowHTML(l.label, colorIn("color", i, null, l.color)); }); }
    else if (key === "ma" || key === "ma2") {
      cfg.lines.forEach(function (l, i) { html += rowHTML(l.label, numIn("period", i, l.period, 'min="1" max="250"') + colorIn("color", i, null, l.color) + numIn("width", i, l.width || 1, 'min="1" max="4"') + '<button class="k-mini" data-del="' + i + '" title="删除该线">×</button>'); });
      html += '<button class="k-mini" data-add="1" style="margin-top:4px">+ 添加均线</button>';
    } else if (key === "boll") {
      html += rowHTML("周期/倍数", numIn("period", null, cfg.period, 'min="2" max="120"') + numIn("multiplier", null, cfg.multiplier, 'step="0.1" min="0.5" max="4"'));
      [["upper", "上轨"], ["middle", "中轨"], ["lower", "下轨"]].forEach(function (pp) { html += rowHTML(pp[1], colorIn("color", null, pp[0], cfg.colors[pp[0]])); });
    } else if (key === "supertrend") {
      // 2026-10-26 超级趋势：参数照原版（周期/倍数/基准/ATR算法）；颜色走主题涨跌色，不开放自选
      var stSrc = [{ v: 0, t: "hl2" }, { v: 1, t: "close" }, { v: 2, t: "ohlc4" }];
      var stAlgo = [{ v: 1, t: "RMA" }, { v: 0, t: "SMA" }];
      var sel = function (f, v, list) { return '<select data-f="' + f + '">' + list.map(function (o) { return '<option value="' + o.v + '"' + (+v === o.v ? " selected" : "") + ">" + o.t + "</option>"; }).join("") + "</select>"; };
      html += rowHTML("周期/倍数", numIn("period", null, cfg.period, 'min="1" max="200"') + numIn("mult", null, cfg.mult, 'step="0.1" min="0.1" max="20"'));
      html += rowHTML("基准/ATR", sel("src", cfg.src, stSrc) + sel("atrAlgo", cfg.atrAlgo, stAlgo));
      // 2026-11-08 主人标注 88：透明度。越小越淡（1=不透明）。
      html += rowHTML("透明度", '<input type="range" data-f="alpha" min="0.1" max="1" step="0.05" value="' + (cfg.alpha == null ? 1 : cfg.alpha) + '" style="flex:1;min-width:80px">');
    } else if (key === "chanlun") {
      // 2026-10-26 缠论：原 5 项（默认开）；
      // 2026-11-13 夏天：与正本补齐同级。新增项**全默认关**，且三项算法参数做成下拉（原硬编码在 chanlunKd 里）。
      //   面板宽 290px → 下拉各占一行、复选框一行两项，不横向堆叠。
      var ckIn = function (f, v, lab) { return '<label style="display:inline-flex;align-items:center;gap:4px;white-space:nowrap"><input type="checkbox" data-f="' + f + '" ' + (v !== false ? "checked" : "") + ">" + lab + "</label>"; };
      var ckPen = function (f, v, lab) { return '<label style="display:inline-flex;align-items:center;gap:4px;white-space:nowrap"><input type="checkbox" data-f="' + f + '" ' + (v === true ? "checked" : "") + ">" + lab + "</label>"; };
      // 缠论专用行：标签不压缩、内容可换行（面板只 290px，4 个复选框 + 数字一行放不下 → 硬塞会出现横向滚动条）
      var row2 = function (lab, inner) {
        return '<div class="k-row" style="flex-wrap:wrap;gap:2px 6px">'
          + '<span style="flex:0 0 auto;white-space:nowrap;color:var(--dim)">' + lab + "</span>"
          + '<span style="flex:1 1 auto;min-width:0;display:flex;flex-wrap:wrap;gap:2px 9px;align-items:center">' + inner + "</span>"
          + "</div>";
      };
      var selIn = function (f, v, list) {
        return '<select data-f="' + f + '" style="flex:1 1 auto;min-width:0;max-width:100%;font-size:0.7rem">' + list.map(function (o) {
          return '<option value="' + o[0] + '"' + (String(v) === String(o[0]) ? " selected" : "") + ">" + o[1] + "</option>";
        }).join("") + "</select>";
      };
      html += row2("显示", ckIn("showPens", cfg.showPens, "笔") + ckIn("showSegs", cfg.showSegs, "线段") + ckPen("showMerge", cfg.showMerge, "合并K") + ckPen("showFractal", cfg.showFractal, "分型")
        + numIn("mergeWidth", null, cfg.mergeWidth || 14, 'min="2" max="40" step="1" style="width:38px" title="合并矩形宽度（px）；受「不超过半根 K 间距」限幅，放大到十几根 K 线后才看得出差别"'));
      html += row2("中枢", ckIn("boxPen", cfg.boxPen, "笔中枢") + ckIn("boxSeg", cfg.boxSeg, "线段中枢"));
      html += row2("买卖点", ckPen("showSegBSP", cfg.showSegBSP, "线段") + ckPen("showPenBSP", cfg.showPenBSP, "笔") + ckPen("showTrend", cfg.showTrend, "趋势读数"));
      html += row2("档位", selIn("bspRange", cfg.bspRange || "last", [["last", "最新"], ["all", "全部历史"]]));
      // 2026-11-13 晚（主人要）：买卖点画在哪里 —— 极值日 = 事后回标（看着准，当天不可见）；确认日 = 结构定稿那根（当时真正可用）
      html += row2("标注", selIn("bspAnchor", cfg.bspAnchor || "extreme", [["extreme", "极值日"], ["confirm", "确认日"]]));
      html += row2("笔价值区", ckPen("penValue", cfg.penValue, "显示") + numIn("penValueN", null, cfg.penValueN || 3, 'min="2" max="10" step="1" style="width:44px"') + '<span style="color:var(--dim);font-size:0.66rem">笔</span>');
      // 算法三项默认收起（面板 290px 宽 + 60vh 高，全部展开会逼用户滚屏）——展开后仍是三行完整下拉，不截断选项文字
      html += '<details style="margin:2px 0"><summary style="cursor:pointer;font-size:0.72rem;color:var(--dim);margin:2px 0">算法参数（笔 / 线段 / 中枢版本）</summary>'
        + row2("笔算法", selIn("penAlgo", cfg.penAlgo, [[0, "严笔"], [1, "严笔+突破"]]))
        + row2("线段算法", selIn("segAlgo", cfg.segAlgo, [[0, "原著"], [1, "改良"], [2, "特征分型"], [3, "特征分型+突破"]]))
        + row2("中枢版本", selIn("boxAlgo", cfg.boxAlgo, [[0, "经典"], [1, "智能"]]))
        + '</details>';
    }
    container.innerHTML = html;
    container.querySelectorAll("input").forEach(function (inp2) {
      inp2.onchange = function () {
        var f = inp2.dataset.f, i = inp2.dataset.i != null ? +inp2.dataset.i : null, k = inp2.dataset.k;
        if (key === "defaultTrend") { cfg.lines[i].color = inp2.value; }
        else if (key === "ma" || key === "ma2") { if (f === "period") cfg.lines[i].period = +inp2.value || 1; else if (f === "color") cfg.lines[i].color = inp2.value; else cfg.lines[i].width = +inp2.value || 1; }
        else if (key === "boll") { if (f === "period") cfg.period = +inp2.value || 20; else if (f === "multiplier") cfg.multiplier = +inp2.value || 2; else cfg.colors[k] = inp2.value; }
        else if (key === "supertrend") { if (f === "period") cfg.period = Math.max(1, +inp2.value || 10); else if (f === "mult") cfg.mult = +inp2.value || 3; else if (f === "alpha") cfg.alpha = Math.max(0.1, Math.min(1, +inp2.value || 1)); }
        else if (key === "chanlun") {
          if (f === "penValueN") cfg.penValueN = Math.max(2, Math.min(10, +inp2.value || 3));
          else if (f === "mergeWidth") cfg.mergeWidth = Math.max(2, Math.min(40, +inp2.value || 14));
          else cfg[f] = inp2.checked;
        }
        saveSettings(); if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); }
      };
    });
    // 下拉框（select 不进上边的 input 选择器，单独绑）
    container.querySelectorAll("select").forEach(function (s2) {
      s2.onchange = function () {
        var f = s2.dataset.f;
        if (key === "supertrend") {
          if (f === "src") cfg.src = +s2.value | 0; else if (f === "atrAlgo") cfg.atrAlgo = +s2.value | 0;
        } else if (key === "chanlun") {
          // 2026-11-13 夏天：档位 / 标注位置是枚举字符串，其余三项是整数档位
          if (f === "bspRange") cfg.bspRange = (s2.value === "all") ? "all" : "last";
          else if (f === "bspAnchor") cfg.bspAnchor = (s2.value === "confirm") ? "confirm" : "extreme";
          else cfg[f] = +s2.value | 0;
        } else return;
        saveSettings(); if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); }
      };
    });
    container.querySelectorAll("button[data-del]").forEach(function (btn) { btn.onclick = function () { cfg.lines.splice(+btn.dataset.del, 1); saveSettings(); fillParams(container, key, cfg); if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); } }; });
    var addBtn = container.querySelector("button[data-add]"); if (addBtn) addBtn.onclick = function () {
      // 2026-11-15（标注 N92 主人）：点「+ 添加均线」不直接生成均线，先让用户输周期，确认后才落一条。
      //   旧行为是自动挑一个未占用周期（5/10/20…）先建出来，用户还得再改一次 → 多余两步。
      //   这里只插入一行临时输入（不进 cfg.lines），取消或失焦不输入就什么也不发生。
      var palArr = ["#2196F3", "#E91E63", "#FF9800", "#8B5CF6", "#10B981", "#64748B"];
      var exist = container.querySelector(".k-ma-new");
      if (exist) { var ei = exist.querySelector("input"); if (ei) ei.focus(); return; }
      var box = document.createElement("div");
      box.className = "k-row k-ma-new";
      box.style.cssText = "gap:4px";
      box.innerHTML = '<span style="width:56px;color:var(--dim)">新均线</span>'
        + '<input type="number" min="1" max="250" step="1" placeholder="周期" title="输入均线周期（1-250），回车或点「生成」落一条；空着点取消不生成" style="width:64px">'
        + '<button class="k-mini" data-maok="1">生成</button>'
        + '<button class="k-mini" data-macancel="1">取消</button>';
      addBtn.parentNode.insertBefore(box, addBtn);
      var inp = box.querySelector("input");
      var bad = function (msg) { inp.style.borderColor = "var(--danger)"; inp.title = msg; inp.focus(); };
      var commit = function () {
        if (!inp) return;
        var p = Math.round(+inp.value);
        if (!(p >= 1 && p <= 250)) { bad("请输入 1-250 的整数周期"); return; }
        if (cfg.lines.some(function (l) { return +l.period === p; })) { bad("已有 MA" + p + "，换一个周期"); return; }
        cfg.lines.push({ label: "MA" + p, period: p, color: palArr[cfg.lines.length % palArr.length], width: 1, visible: true });
        saveSettings(); fillParams(container, key, cfg); if (lastBars.length) { buildMain(toKLineData(lastBars)); renderLegend(); }
      };
      box.querySelector("[data-maok]").onclick = commit;
      box.querySelector("[data-macancel]").onclick = function () { box.remove(); };
      inp.onkeydown = function (e) {
        if (e.key === "Enter") { e.preventDefault(); commit(); }
        else if (e.key === "Escape") { e.preventDefault(); box.remove(); }
        else { inp.style.borderColor = ""; inp.title = ""; }
      };
      inp.focus();
    };
  }
  function renderSubList() {
    var box = $("kIndSub"); if (!box) return; box.innerHTML = "";
    reconcileSubOrder();   // 历史设置不含后加副图键 → 补回（硬刷新也能看到新项）
    DEFAULTS.sub.paneOrder.forEach(function (key, idx) {
      var def = SUB_DEFS.find(function (d) { return d.key === key; }); if (!def) return;
      var wrap = document.createElement("div"); wrap.style.cssText = "border-bottom:0.5px solid var(--line);padding:1px 0";
      var row = document.createElement("div"); row.style.cssText = "display:flex;align-items:center;gap:4px;font-size:0.75rem;padding:3px 0";
      var on = key === "rsi" ? DEFAULTS.sub.rsi.enabled : DEFAULTS.sub[key];
      // 2026-10-16 主人：副图列表项**不得换行**（面板宽固定 290px）。
      //   「主力动向」只显示名（说明入 title）；其余项保留 desc 但强制单行 + 省略号，
      //   同样以 title 承载完整说明——信息不丢，悬停可见。
      var descHtml = (key === "mf") ? "" : ' <span class="k-desc" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0;flex:1">' + esc(def.desc) + '</span>';
      var rowTitle = esc(def.name + "：" + def.desc);
      row.innerHTML = '<span class="k-drag" draggable="true" title="拖动排序">⠿</span>' +
        '<label title="' + rowTitle + '" style="flex:1;min-width:0;display:flex;align-items:center;gap:6px;cursor:pointer;white-space:nowrap;overflow:hidden"><input type="checkbox" ' + (on ? "checked" : "") + "> <span style=\"white-space:nowrap\">" + esc(def.name) + "</span>" + descHtml + "</label>";
      var cb = row.querySelector("input"); cb.onchange = function () { if (key === "rsi") DEFAULTS.sub.rsi.enabled = cb.checked; else DEFAULTS.sub[key] = cb.checked; saveSettings(); rebuildSubs(); };
      // 主力动向·回顾周期 N（2026-10-16）：默认 20；改值 → 存设置 + 重取一次（服务端按 N 现算 Q）
      if (key === "mf") {
        var lbi = document.createElement("input");
        lbi.type = "number"; lbi.min = "1"; lbi.max = "120"; lbi.value = (DEFAULTS.sub.mfLookback || 20);
        lbi.title = "回顾周期 N（历史基准 = REF(MA(ABS(主力资金),N),1)，不含当日）";
        lbi.style.cssText = "width:44px;font-size:0.72rem";
        lbi.onchange = function () {
          var v = Math.max(1, Math.min(120, +lbi.value || 20)); lbi.value = v;
          DEFAULTS.sub.mfLookback = v; mfLookback = v; saveSettings(); load(true);
        };
        var mk = row.querySelector(".k-mini"); if (mk) row.insertBefore(lbi, mk); else row.appendChild(lbi);
      }
      wrap.appendChild(row); box.appendChild(wrap);
    });
    bindDragSort(box, function () { return DEFAULTS.sub.paneOrder; },
      function (arr) { DEFAULTS.sub.paneOrder = arr; saveSettings(); rebuildSubs(); },
      renderSubList);
  }
  function rebuildSubs() { if (chart && lastBars.length && cur.period !== "t") { lastInd = calcInd(toKLineData(lastBars)); lastRsi = Ti(toKLineData(lastBars), rsiPeriods()); buildSubs(toKLineData(lastBars), lastInd, lastRsi); renderLegend(); } }

  // ================= 设置持久化 =================
  var SETTINGS_KEY = "kline_lc_settings_v1", _saveTimer = null;
  function deepAssign(dst, src) {
    if (!dst || !src || typeof dst !== "object" || typeof src !== "object") return;
    Object.keys(src).forEach(function (k) {
      var v = src[k];
      if (v && typeof v === "object" && !Array.isArray(v) && dst[k] && typeof dst[k] === "object" && !Array.isArray(dst[k])) deepAssign(dst[k], v);
      else dst[k] = v;
    });
  }
  // 旧单选 level → 新多选 levels（2026-11-08）：只勾选那一层
  function migrateBgLevel(v) {
    if (v !== "l2" && v !== "l3" && v !== "stock") return;
    DEFAULTS.bg.levels = { l2: v === "l2", l3: v === "l3", stock: v === "stock" };
  }
  function mergeSettings(o) {    if (!o || typeof o !== "object") return;
    // ① 迁移旧结构（main/sub 平铺）→ 模板①
    if (o.main) deepAssign(DEFAULTS.tpl.saved[0].main, o.main);
    if (o.sub) deepAssign(DEFAULTS.tpl.saved[0].sub, o.sub);
    // ② 双模板
    if (o.tpl && Array.isArray(o.tpl.saved)) {
      o.tpl.saved.forEach(function (s, i) {
        if (!s || !DEFAULTS.tpl.saved[i]) return;
        if (s.main) deepAssign(DEFAULTS.tpl.saved[i].main, s.main);
        if (s.sub) deepAssign(DEFAULTS.tpl.saved[i].sub, s.sub);
      });
      if (typeof o.tpl.active === "number" && DEFAULTS.tpl.saved[o.tpl.active]) DEFAULTS.tpl.active = o.tpl.active;
    }
    // ③ 全局段（tools / bg）
    ["tools", "bg"].forEach(function (sec) {
      if (o[sec] && typeof o[sec] === "object") deepAssign(DEFAULTS[sec], o[sec]);
    });
    // ③′ 副图窗高按周期隔离（2026-10-12）：deepAssign 对**数组是直接覆盖**，故旧版单数组
    //    （o.tools.paneRatios = [...]）会整体顶掉默认对象结构 ⇒ 合并后立刻归一化为 { d, w, t }。
    //    放在此处（而非仅靠读口懒迁移）是为了让 saveSettings/settingsSnapshot 落盘即为新结构，
    //    旧值只在首次读取时被迁移一次，之后不再以旧格式回写。
    migratePaneRatios();
    // ④ 旧 bg.mode → {on, levels}
    if (o.bg && typeof o.bg.mode === "string") {
      if (o.bg.mode === "off") DEFAULTS.bg.on = false;
      else { DEFAULTS.bg.on = true; migrateBgLevel(o.bg.mode); }
      delete DEFAULTS.bg.mode;
    }
    // ④′ 旧 bg.level（单选）→ bg.levels（多选，2026-11-08）：老设置只开一层，迁移成只勾那一层
    if (o.bg && typeof o.bg.level === "string") {
      migrateBgLevel(o.bg.level);
      delete DEFAULTS.bg.level;
    }
    // ⑤ 重绑活动模板镜像
    DEFAULTS.main = DEFAULTS.tpl.saved[DEFAULTS.tpl.active].main;
    DEFAULTS.sub = DEFAULTS.tpl.saved[DEFAULTS.tpl.active].sub;
    reconcileMainOrder();   // 2026-10-16：旧设置不含后加主图键 → 补回（同 sub 口径）
    reconcileMainKeys();    // 2026-10-26：旧设置不含 supertrend/chanlun 键 → 按默认补齐（幂等，不报错）
    reconcileSubOrder();   // 2026-10-16：旧设置不含后加副图键（mf）→ 补回，否则硬刷新也看不到
  }
  // 时间戳：localStorage 与服务端各存一份，且都带 ts。
  //   2026-11-15（标注 N92 主人）：均线与多空设置重开后回退——根因是启动时
  //   loadBackendSettings() 异步回来，无条件 merge 把**旧的服务端值**盖在本地新值上
  //   （改完设置立刻关 K 线，PUT 还在 400ms 防抖里）。现在只认更新的那一份。
  var _settingsTs = 0;
  function settingsSnapshot() { return { ts: Date.now(), tpl: DEFAULTS.tpl, tools: DEFAULTS.tools, bg: DEFAULTS.bg }; }
  function loadSettings() {
    try {
      var s = localStorage.getItem(SETTINGS_KEY);
      if (s) { var o = JSON.parse(s); _settingsTs = (+o.ts || 0); mergeSettings(o); }
    } catch (e) {}
  }
  function saveSettings() {
    var snap = settingsSnapshot();
    _settingsTs = +snap.ts || Date.now();
    try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(snap)); } catch (e) {}
    if (_saveTimer) clearTimeout(_saveTimer);
    _saveTimer = setTimeout(function () {
      // 读改写：只更新 doc.kline_lc 键，保全其他键（如 tckx 预览页的 main/sub）。
      //   嗅嗅审核（2026-10-06）：GET 失败时**跳过本次 PUT**——不得回退 {} 后 PUT 整分 doc 覆盖他键。
      fetch("/api/kline-indicator-settings").then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
        .then(function (doc) {
          var d = (doc && typeof doc === "object") ? doc : {};
          d.kline_lc = snap;
          try { fetch("/api/kline-indicator-settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(d) }); } catch (e) {}
        }).catch(function () { /* GET 失败 → 本次不写，避免覆盖他键 */ });
    }, 400);
  }
  function loadBackendSettings() {
    fetch("/api/kline-indicator-settings").then(function (r) { return r.ok ? r.json() : null; }).then(function (o) {
      if (!(o && o.kline_lc)) return;
      var svTs = +o.kline_lc.ts || 0;
      // 服务端不比本地新 → 保留本地（本地刚改、PUT 还没落地；旧版服务端数据没有 ts，恒为 0）
      if (svTs < _settingsTs) return;
      mergeSettings(o.kline_lc);
      _settingsTs = svTs;
      // 2026-11-18（标注 N20261115-234410-7「多空选项没有记忆功能，每次重启就丢」）：
      //   根因不是没存，而是**加载后没回灌 UI**：服务端值合进了 DEFAULTS 但按钮/图层停在默认态，
      //   用户看着是关的，点一下反而把「已开」翻成关 → 表现就是「重启丢设置」。
      //   这里补上多空与工具开关的同步（同步函数自身对未打开的弹窗安全）。
      try { refreshBg(); syncBgUI(); } catch (e) {}
      try { syncToolUI(); drawChips(); } catch (e) {}
      // 以服务端为准时顺手回写本地，下次启动两边同源（避免 UI 显服务端、localStorage 还是旧的）
      try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(o.kline_lc)); } catch (e) {}
      renderMainList(); renderSubList(); if (lastBars.length && cur.period !== "t") rebuildSubs();
    }).catch(function () {});
  }

  // ================= 划线 / 价格范围（照抄 tckx） =================
  function initDrawings() {
    var LWD = window.LightweightChartsDrawing;
    if (!LWD || !LWD.DrawingManager) return;
    try {
      drawings = new LWD.DrawingManager(chart, sCandle, {
        magnet: "off",
        // 2026-10-28（主人报「区间成交量测量后不显示成交量」）：
        //   库默认 bars() = candle series.data()，而 LC 的 data() 不保留 volume → 分档全 0 → 画出空框。
        //   这里直接从 lastKd（含 volume）映射，只在库重算 vp 时调用。
        bars: function () {
          if (!lastKd) return [];
          return lastKd.map(function (k) {
            return { time: lcTime(k.timestamp), open: k.open, high: k.high, low: k.low, close: k.close, volume: k.volume };
          });
        },
        // 区间成交量专用取数（2026-11-11 主人：区间成交量改 1 分钟线）：
        //   只影响 fixed-range-volume-profile 的分档算量；其余划线工具仍走上面的 bars。
        volumeProfileBars: function () { return _vpBars(); },
      });
      window.__KLINE_DRAW = drawings;
      // 价值区统一读法给 vendor 用（2026-11-13 夏天）：区间成交量、右键框、锁图标同一函数
      window.__KLINE_VP_READ = function (bars, lo, hi, pct) { return _vpReadStat(bars, lo, hi, pct, 0.01); };
      window.__KLINE_VP_RANGE = function (t0, t1) { return _vpDailyRange(t0, t1); };
      window.__KLINE_VP_BARS = function (t0, t1) { return _vpBarsInRange(t0, t1, false); };
      window.__KLINE_VP_TRACE = function () { return _vpTrace.slice(); };
      // 2026-11-12 主人：关掉“吸附点”，并且时间锚点取光标下最近的 K 线（不是上一根）。
      //   LC `coordinateToTime` 在两根之间可能回上一根；改用 logical 四舍五入，指针在哪根就选哪根。
      try {
        var _dc = drawings.coords;
        if (_dc && !_dc.__exactBarTime) {
          _dc.__exactBarTime = true;
          _dc.xToTime = function (x) {
            var ts = chart.timeScale();
            var arr = (_dc.bars ? _dc.bars() : []) || [];
            if (!arr.length) return ts.coordinateToTime ? ts.coordinateToTime(x) : null;
            var i = _barIndexAtX(x, ts, arr.length);
            if (i == null) return ts.coordinateToTime ? ts.coordinateToTime(x) : null;
            return arr[i] ? arr[i].time : null;
          };
        }
      } catch (e) { /* 库无 coords 就保持原行为 */ }
      try { drawings.on("change", function () { if (cur && cur.code) saveDraw(cur.code); _vpSchedule(800); }); } catch (e) { /* 库无 on 就不自动存 */ }
      loadAnnotations();
      bindDragDraw();
    } catch (e) { drawings = null; }
  }

  // ================= 区间成交量 · 1 分钟精细档（2026-11-11 主人） =================
  //   问题：区间成交量原来直接拿**图表周期根**（日线）的 volume，把一整天的成交摊到当天最高–最低，
  //         一天被抹平成一整段 → 看不出成交量真正的分布（主人：周期粒度太粗）。
  //   数据源（主人 2026-11-11 纠正：不止 15 天，是两个源）：
  //     · 近期 = 1m bars（eltdx bars.get，只覆盖最近约 15 个交易日）；
  //     · 历史 = minutes.history（协议 0x0FB4，实测深到 2016 年）。
  //     两者统一走 `/api/intraday/{code}?date=YYYYMMDD`（后台近 10 日走 1m bars，更早自动落 history）。
  //   做法：区间里**按日**取 1 分钟点，每点的成交量放在该分钟的价格上（1 分钟粒度，不再摊平整天）；
  //         某天取不到 / 点数太少（开盘半小时内）才保留原日线根，图不会缺块。
  //   复权：日线是前复权、分钟是原始价 ⇒ 逐日按「日线收盘 ÷ 当日末根分钟收盘」归一；
  //         成交量校验：分钟量合计 < 日线量 98% 视为数据残缺 → 该日仍用日线根，不凑假分布。
  //   接缝：库把区间成交量的算量封在内部，只认 series bars；这里走 DrawingManager 的
  //         volumeProfileBars 覆盖口（vendor/lightweight-charts-drawing.umd.js 2026-11-11 补丁），
  //         只影响区间成交量，其余依赖 bars 的工具（持仓/形态等）不变。
  var VP_HIST_MAX_DAYS = 250;  // 单轮最多补多少天（≈1 年；更早的日期沿用日线根）
  var VP_PARALLEL = 5;         // 并发取数（本地服务，5 路够快）
  var VP_MIN_POINTS = 30;      // 少于 30 个分钟点（开盘半小时内/停牌）不替换
  var VP_DAY_TTL_MS = 120000;  // 取不到/残缺 → 2 分钟内不重试
  var _vpDays = {};            // date8 → { p: "m1", bars, complete }
  var _vpTried = {};           // date8 → 上次尝试时刻（ms）
  var _vpCode = "";            // 缓存归属代码（换票即清）
  var _vpMerged = null;        // 合并后的 vp bars（懒算 + 失效）
  var _vpBusy = false;
  var _vpTimer = 0;
  var _vpLog = [];              // 取数轨迹（最近 40 条，调试/排障用）
  var _vpAfterChange = null;     // 取数完成后的回调（右键测距卡要重算成交量）

  function _vpReset() { _vpDays = {}; _vpTried = {}; _vpMerged = null; }
  function _vpSync() {
    var code = (cur && cur.code) || "";
    if (code !== _vpCode) { _vpCode = code; _vpReset(); }
  }

  /* 合并后的 bars：日线根 → 有完整分钟覆盖的日期换成该日的分钟根（价格按当日复权比归一）。
     库的区间成交量按时间窗过滤，本数组只需升序、可包含窗口外的根（多出的自然被过滤掉）。 */
  // HARD（2026-11-13 夏天）：区间成交量链路（_vpBars / _vpBarsInRange / _vpDailyRange /
  //   _vpNeedDays / _vpAutoRows / _vpStableRows）的唯一数据源是 lastBars。
  //   lastKd 只服务状态栏、点击定位这类“当前批次”场景，一律不得用来按索引取 K 线。
  function _vpBars() {
    _vpSync();
    if (_vpMerged) return _vpMerged;
    if (!lastBars || !lastBars.length) return (_vpMerged = []);
    var out = [], useMin = !!(cur && cur.period === "d" && !cur.isIndex);
    for (var i = 0; i < lastBars.length; i++) {
      var db = lastBars[i];
      var d8 = String(db.t || "").replace(/\D/g, "").slice(0, 8);
      var rec = useMin ? _vpDays[d8] : null;
      var useMinute = false, sumV = 0, vf = 1;
      if (rec && rec.bars && rec.bars.length) {
        for (var q = 0; q < rec.bars.length; q++) sumV += +rec.bars[q].v || 0;
        var kv = +db.v || 0;
        // 分钟源通常不含开盘集合竞价（约 7%），不能因此退回日线均匀摊；
        //   覆盖 ≥90% 时用分钟形状，并按日线总量归一，保证 fast/non-fast 总量一致。
        useMinute = !(kv > 0 && sumV < kv * 0.90);
        if (useMinute && kv > 0 && sumV > 0) vf = kv / sumV;
      }
      if (useMinute) {
        var last = rec.bars[rec.bars.length - 1];
        var mc = +(last.c) || 0, kc = +db.c || 0;
        var f = (mc > 0 && kc > 0) ? (kc / mc) : 1;      // 前复权归一（无除权时恒 1）
        for (var j = 0; j < rec.bars.length; j++) {
          var mb = rec.bars[j];
          var ts = toTs(mb.t); if (ts == null) continue;
          out.push({ time: lcTime(ts), open: +mb.o * f, high: +mb.h * f, low: +mb.l * f, close: +mb.c * f, volume: (+mb.v || 0) * vf, m: 1 });
        }
      } else {
        out.push({ time: lcTime(toTs(db.t)), open: +db.o, high: +db.h, low: +db.l, close: +db.c, volume: +db.v || 0, m: 0 });
      }
    }
    out.sort(function (a, b) { return a.time - b.time; });
    _vpMerged = out;
    return out;
  }

  // 统一取区间 bars（2026-11-13 夏天）：右键框、划线工具、vendor 都走这一个过滤。
  //   fast=true 只换数据源（当前周期根），过滤规则不变；normal 用 _vpBars（分钟+日线回退）。
  function _vpBarsInRange(t0, t1, fast) {
    var out = [];
    t0 = +t0; t1 = +t1;
    if (!(t1 > t0)) return out;
    // 日/周线锚点是当日 00:00：结束边界必须覆盖最后一天整天的分钟点。
    var end = (cur && (cur.period === "d" || cur.period === "w")) ? t1 + 86399 : t1;
    if (fast) {
      for (var i = 0; lastBars && i < lastBars.length; i++) {
        var b = lastBars[i]; if (!b) continue;
        var bt = lcTime(toTs(b.t));
        if (bt == null || bt < t0 || bt > end) continue;
        out.push({ time: bt, open: +b.o, high: +b.h, low: +b.l, close: +b.c, volume: +b.v || 0, m: 0 });
      }
      return out;
    }
    var all = _vpBars();
    for (var j = 0; j < all.length; j++) {
      var q = all[j];
      if (q && q.time >= t0 && q.time <= end) out.push(q);
    }
    return out;
  }

  // 图上所有区间成交量框覆盖到的日线日期（只补这些天；没框就不取数）
  function _vpNeedDays() {
    if (!drawings || !lastBars || !lastBars.length) return [];
    if (!cur || cur.period !== "d" || cur.isIndex) return [];
    var list = [];
    try { list = drawings.drawings() || []; } catch (e) { return []; }
    var lo = null, hi = null;
    for (var i = 0; i < list.length; i++) {
      var d = list[i];
      if (!d || d.kind !== "fixed-range-volume-profile" || !d.points || d.points.length < 2) continue;
      var a = lcTimeToDate8(d.points[0].time), b = lcTimeToDate8(d.points[1].time);
      if (!a || !b) continue;
      var mn = a < b ? a : b, mx = a < b ? b : a;
      if (lo == null || mn < lo) lo = mn;
      if (hi == null || mx > hi) hi = mx;
    }
    if (lo == null) return [];
    var seen = {}, days = [];
    for (var j = 0; j < lastBars.length; j++) {
      var d8 = String(lastBars[j].t || "").replace(/\D/g, "").slice(0, 8);
      if (d8 >= lo && d8 <= hi && !seen[d8]) { seen[d8] = 1; days.push(d8); }
    }
    days.sort();
    return days;
  }

  function _vpSchedule(ms) {
    if (_vpTimer) clearTimeout(_vpTimer);
    _vpTimer = setTimeout(function () { _vpTimer = 0; _vpEnsure(); }, ms == null ? 600 : ms);
  }

  /* 补齐：区间里**按日**取 1 分钟（近期 1m bars / 历史 minutes.history，统一走 /api/intraday）。
     只补缺的日期；并发 5 路；补完一次 drawings.redraw() 重算分档。 */
  function _vpEnsure() {
    if (_vpBusy) return;
    _vpSync();
    var days = _vpNeedDays();
    if (!days.length) return;
    var now = Date.now(), miss = [], lastDay = days[days.length - 1], i, d;
    for (i = 0; i < days.length; i++) {
      d = days[i];
      var rec = _vpDays[d];
      var has = !!(rec && rec.bars && rec.bars.length);
      // 最新一天（盘中）点数还在长：过了 TTL 就重取；其它日期有数据就跳过
      if (has && !(d === lastDay && !rec.complete)) continue;
      if (_vpTried[d] && now - _vpTried[d] < VP_DAY_TTL_MS) continue;
      miss.push(d);
    }
    if (!miss.length) return;
    miss.sort();
    _vpFetchDays(miss);
  }

  /* 取指定日期的 1 分钟（区间成交量与右键测距共用）：只补传入的日期，并发 5 路。 */
  function _vpFetchDays(miss) {
    if (_vpBusy || !miss || !miss.length) return;
    miss = miss.slice().sort();
    if (miss.length > VP_HIST_MAX_DAYS) miss = miss.slice(-VP_HIST_MAX_DAYS);
    var code = _vpCode, myDays = _vpDays, myTried = _vpTried;
    var queue = miss.slice(), active = 0, changed = false, finished = false, i;
    var okCount = 0;
    _vpBusy = true;
    var finish = function () {
      if (finished) return;
      finished = true;
      _vpBusy = false;
      _vpLog.push("done miss=" + miss.length + " ok=" + okCount);
      if (_vpLog.length > 40) _vpLog.shift();
      if (changed) {
        _vpMerged = null;
        _vpLineEpoch++; _vpLineCache = {};
        if (cur && cur.code === code) { try { drawings.redraw(); } catch (e) {} }
      }
      if (_vpAfterChange) { try { _vpAfterChange(); } catch (e) {} }
    };
    var next = function () {
      if (!queue.length) { if (!active) finish(); return; }
      var day = queue.shift();
      active++;
      _vpLog.push("m1 " + day);
      if (_vpLog.length > 40) _vpLog.shift();
      var u = "/api/intraday/" + encodeURIComponent(code) + "?date=" + day;
      fetch(u).then(function (r) { return r.ok ? r.json() : null; }).then(function (j) {
        active--;
        if (cur && cur.code !== code) { queue.length = 0; return finish(); }
        var pts = (j && Array.isArray(j.points)) ? j.points : [];
        var dayOpen = 0;
        for (var di = 0; lastBars && di < lastBars.length; di++) {
          if (String(lastBars[di].t || "").replace(/\D/g, "").slice(0, 8) === day) { dayOpen = +lastBars[di].o || 0; break; }
        }
        var arr = [], prevC = dayOpen > 0 ? dayOpen : 0;
        for (var y = 0; y < pts.length; y++) {
          var pt = pts[y], hm = String(pt.t || ""), v = +pt.volume || 0, c = +pt.close;
          if (hm.length !== 5 || !(v > 0) || !(c > 0)) continue;
          // 2026-11-12 主人：分时点带 1 分钟真实开高低（后端新增字段）；
          //   成交量必须按当分钟高低摊量，否则每分钟量全堆在收盘价上 → 中间出现大量空档。
          var o = +pt.open, hi = +pt.high, lo = +pt.low;
          if (!(o > 0)) o = prevC > 0 ? prevC : c;
          if (!(hi > 0) || !(lo > 0) || hi < lo) { hi = c; lo = c; }
          // 历史分钟源 open=high=low=close（没有真实开高低）：
          //   若还用 o=c 判涨跌，整段会全判成上涨（全红）。改用上一分钟收盘作为本分钟开盘。
          if (hi === lo && o === c && prevC > 0) o = prevC;
          // 历史分钟源只有收盘价（h=l=c）→ 用上一分钟收盘补出这一分钟的价格路径，
          //   否则每分钟量全堆在收盘价，200 档里会出现大量空档（2026-11-12 主人报）。
          if (hi === lo && prevC > 0 && prevC !== c) { hi = Math.max(prevC, c); lo = Math.min(prevC, c); }
          arr.push({ t: day + " " + hm, o: o, h: hi, l: lo, c: c, v: v });
          prevC = c;
        }
        if (arr.length >= VP_MIN_POINTS) {
          myDays[day] = { p: "m1", bars: arr, complete: arr.length >= 230 };
          changed = true;
          okCount++;
        } else {
          myTried[day] = Date.now();
        }
        next();
      }).catch(function () {
        active--;
        myTried[day] = Date.now();
        next();
      });
    };
    for (i = 0; i < VP_PARALLEL && queue.length; i++) next();
    if (!active && !queue.length) finish();
  }

  /* 划线按票隔离（2026-11-05 标注 79，主人追问「其他画线有没有这个问题」）
     **所有**画线（线段/水平线段/射线/矩形/百分比线/对称角度线/文字/区间成交量）
     都存进同一个 DrawingManager 实例的 list，而 setData 不会清它 ⇒ 全部会串票。
     这里用库自带 exportJSON / importJSON 按代码存一份：换票 = 存旧 → 清空 → 取新。
     只在内存里（刷新页面即丢，与改动前一致，不新增落盘口径）。 */
  var _drawStore = {};
  function drawKey(code) { return String(code || "").toUpperCase(); }

  /* 落盘（2026-11-05 主人：重启电脑后划线与标签要留着）
     载体复用现有的 `/api/kline-indicator-settings`（MISC 文件、原子写、带备份与审计）：
       { kline_lc: {...指标设置}, annotations: { drawings: {code:[...]}, labels: {code:[...]} } }
     前端指标设置写入是「GET 整分 → 只改 kline_lc → PUT 整分」，未知顶层键会保留 ⇒
     把 annotations 放顶层就不会被指标写入擦掉。 */
  var _annDoc = null, _annTimer = 0;
  /* 标签（2026-11-05 主人：重启后要留着）
     labels.js 本来只存 localStorage；现在每次写完通过 __KLINE_LABEL_CHANGED 告诉本层，
     并标记 touched，flush 时与远端 annotations.labels 合并后一起落盘。 */
  var _labelStore = {}, _labelTouched = {};
  window.__KLINE_LABEL_CHANGED = function (code, list) {
    var k = drawKey(code);
    if (!k) return;
    _labelStore[k] = Array.isArray(list) ? list : [];
    _labelTouched[k] = 1;
    flushAnnotations();
  };
  function loadAnnotations() {
    fetch("/api/kline-indicator-settings").then(function (r) { return r.ok ? r.json() : null; })
      .then(function (doc) {
        _annDoc = (doc && typeof doc === "object") ? doc : {};
        var a = _annDoc.annotations;
        if (!a || typeof a !== "object") return;
        var dm = a.drawings || {};
        Object.keys(dm).forEach(function (k) {
          if (_drawStore[k]) return;
          try { _drawStore[k] = JSON.stringify(Array.isArray(dm[k]) ? dm[k] : []); } catch (e) { /* 单条坏数据跳过 */ }
        });
        // 远端到货晚于首张图：当前票若还没画线，补一次恢复
        if (cur && cur.code && drawings && drawings.drawings && !drawings.drawings().length) {
          try { restoreDraw(cur.code); } catch (e) { /* 不影响看图 */ }
        }
        // 标签：远端优先写回 localStorage（同 code 以远端为准；本地多出来的 code 保留）
        var lbm = a.labels;
        if (lbm && typeof lbm === "object") {
          try {
            var LKEY = "klm_labels_v1";       // 与 labels.js::KEY 一致，改一处必改两处
            var curMap = {};
            try { curMap = JSON.parse(localStorage.getItem(LKEY) || "{}") || {}; } catch (e2) { curMap = {}; }
            Object.keys(lbm).forEach(function (k) {
              if (Array.isArray(lbm[k]) && lbm[k].length) curMap[k] = lbm[k];
            });
            localStorage.setItem(LKEY, JSON.stringify(curMap));
            if (typeof window.__KLINE_LABELS_RELOAD === "function") {
              try { window.__KLINE_LABELS_RELOAD(); } catch (e3) { /* 重画失败不影响数据 */ }
            }
          } catch (e4) { /* localStorage 不可用：只保留内存 */ }
        }
      })
      .catch(function () { _annDoc = {}; });
  }
  function flushAnnotations() {
    if (_annTimer) return;
    _annTimer = setTimeout(function () {
      _annTimer = 0;
      var doc = (_annDoc && typeof _annDoc === "object") ? _annDoc : {};
      var draw = {};
      Object.keys(_drawStore).forEach(function (k) {
        try {
          var arr = JSON.parse(_drawStore[k]);
          if (Array.isArray(arr) && arr.length) draw[k] = arr;
        } catch (e) { /* 坏 JSON 不写入 */ }
      });
      doc.annotations = Object.assign({}, doc.annotations || {}, { drawings: draw });
      // 标签：远端原有 + 本次会话动过的覆盖/删除
      var lbo = (doc.annotations && doc.annotations.labels) || {};
      var lbOut = {};
      Object.keys(lbo).forEach(function (k) { lbOut[k] = lbo[k]; });
      Object.keys(_labelTouched).forEach(function (k) {
        var v = _labelStore[k];
        if (Array.isArray(v) && v.length) lbOut[k] = v; else delete lbOut[k];
      });
      doc.annotations.labels = lbOut;
      try {
        fetch("/api/kline-indicator-settings", {
          method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(doc),
        });
      } catch (e) { /* 存不下不影响当前操作 */ }
    }, 600);
  }
  function saveDraw(code) {
    if (_restoring) return;
    if (!code || !drawings || typeof drawings.exportJSON !== "function") return;
    try {
      _drawStore[drawKey(code)] = drawings.exportJSON();
      flushAnnotations();
    } catch (e) { /* 存不下不影响换票 */ }
  }
  var _restoring = false;   // 恢复期间抑制 change→save，防把自己的数据写成空
  function restoreDraw(code) {
    if (!drawings) return;
    // 先取快照再 clear：clear() 会触发 change → saveDraw，先取就不会让空数组盖掉已存的
    var s = code ? _drawStore[drawKey(code)] : null;
    _restoring = true;
    try { drawings.clear(); } catch (e) { /* 清不掉也不阻断 */ }
    if (s && s !== "[]") { try { drawings.importJSON(s); } catch (e) { /* 坏数据就当没存过 */ } _ddRefreshVpStyles(); }
    _restoring = false;
  }
  // 2026-11-08 主人：已存划线里带的是**保存当时**的样式快照 —— 改默认样式（主题色/框色/透明度）
  //   对旧划线不生效，表现为「代码改了但图上没变」。每次恢复后按当前主题重算一次区间成交量的 style.vp；
  //   用户自己调过的 rows / vaVolume / vpTransparency 仍在 `_ddVpStyle` 里优先，不会被重置。
  function _ddRefreshVpStyles() {
    if (!drawings || typeof drawings.drawings !== "function") return;
    var list = [];
    try { list = drawings.drawings() || []; } catch (e) { return; }
    var changed = false;
    for (var i = 0; i < list.length; i++) {
      var d = list[i];
      if (!d || d.kind !== "fixed-range-volume-profile" || !d.id) continue;
      try {
        var vp = _ddVpStyle("fixed-range-volume-profile", d.style || {}, d.points);
        // 库的 update(t) 是「按 t.id 替换整个对象」，不是合并 → 必须传完整 drawing（含 id/kind/points）
        drawings.update(Object.assign({}, d, { style: Object.assign({}, d.style || {}, { vp: vp }) }));
        changed = true;
      } catch (e) {}
    }
    if (changed) { try { drawings.redraw(); } catch (e) {} }
  }

  // ================= 拖拽式划线（2026-10-19 主人） =================
  // 需求（主人原话）：所有划线工具逻辑统一 —— 选中工具后**左键按下=起点、左键松开=终点**，
  //   过程中实时预览，松开即完成；点击已有划线出现调整框，左键可拖动/调整，右键可设置与删除。
  // 与库自带行为的差别（实测）：库是「点击放置」——点一下定第一个点、再点一下定第二个点。
  //   本段在捕获阶段拦下库的 pointerdown，自己实现「按下→拖动→松开」两锚点语义：
  //     · 两锚点类（线段/矩形/斐波那契/…，spec.pointCount===2 且非 variableLength）
  //       → 按下取首点、移动实时预览、松开取末点并落库；
  //     · 单点类（水平线/垂直线/十字线/价格标签…，pointCount===1）→ 按下即落库（无拖拽语义）；
  //     · 变长类（折线/路径/刷子…，variableLength）与手绘类（freehand）→ **不接管**，保留库原生交互。
  //   已有划线的「点击选中 + 拖动 + 右键菜单」由库原生 + 本段的右键菜单共同负责。
  var _ddTool = null;       // 当前选中的工具名（含别名 hsegment/pct-line）
  var _ddState = null;      // {kind, a(数据点), aPx, moved}
  var _ddPreview = null;    // {kind, points:[a,b]} —— 拖动中的临时预览（不入库）
  var DD_MIN_PX = 3;        // 位移小于此值视为「单击」，按库原生逻辑处理

  // 工具别名（2026-10-19 主人）：
  //   · hsegment  → 水平线段：库没有该 kind，用 trend-line 构造后**把末点价格拉平到首点**
  //     （两端等高 = 水平；不画到无限延伸，与库的 horizontal-line 区分）。
  //   · pct-line  → 百分比线：库的 fib-retracement 本质就是按比例分层，改成整数百分比刻度。
  //   · ray / trend-angle / text 直接用库原生 kind。
  var DD_ALIAS = {
    hsegment: { base: "trend-line", label: "水平线段" },
    "pct-line": { base: "fib-retracement", label: "百分比线" },
    ray: { base: "ray", label: "射线" },
    // 对称角度线：库的 trend-angle 只画「一条线 + 角度弧」，没有镜像臂。
    //   2026-10-19 主人给样式：设定一边 → 另一边关于竖直轴镜像、两侧都无限延长、中间一条竖轴。
    //   故这里 base 用 ray（射线=过 b 点继续延伸），落库时由 _ddAddSym() 生成 2 臂 + 1 轴。
    "trend-angle": { base: "ray", label: "对称角度线", sym: true },
    text: { base: "text", label: "文字" }
  };
  // 百分比线的分层（整数百分比，比斐波那契小数更直观；负值为下延区间）。
  //   注意：库**不读** levels[].label —— 标签由 style.fibLevelsAsPercents 决定
  //   （true 时把 coeff 渲染成 `xx.xx%`，false 时用 fib 分数写法）。故这里只给 coeff/颜色，
  //   并在构造时置 fibLevelsAsPercents=true（见 _ddBuild）。
  //   分层按主人 2026-10-19 给的样式图：0%（起点）→ 100%（终点），中间 25/33.3/50。
  //   几何语义：第 1 点 = 0% = 基准，第 2 点 = 100% → **X 移动改段长、Y 移动改整体高度**。
  //   颜色：主人 2026-10-19「不要使用几种颜色，以设置的颜色为准」→ 全部层级同色。
  function _ddPctLevels(color) {
    var c = color || "#4da3ff";
    return [0, 25, 33.3, 50, 100].map(function (v) {
      return { coeff: v / 100, color: c, visible: true };
    });
  }

  // ---- 划线样式偏好（2026-10-19 主人：设置要持久化，下次不用重设）----
  var DD_PREFS_KEY = "kline.dd.prefs.v1";
  var _ddPrefs = {};
  try { _ddPrefs = JSON.parse(localStorage.getItem(DD_PREFS_KEY) || "{}") || {}; } catch (e) { _ddPrefs = {}; }
  function _ddSavePrefs() {
    try { localStorage.setItem(DD_PREFS_KEY, JSON.stringify(_ddPrefs)); } catch (e) {}
  }
  function _ddPref(tool) {
    return _ddPrefs[tool] || (_ddPrefs[tool] = {});
  }
  // 把某工具的偏好翻译成库 style 片段
  function _ddPrefsFor(tool) {
    var p = _ddPrefs[tool];
    var out = {};
    if (!p) return out;
    ["color", "lineWidth", "width", "fillBackground", "backgroundColor", "transparency"].forEach(function (k) {
      if (p[k] != null) out[k] = p[k];
    });
    return out;
  }
  // 落库后的 kind → 中文标签。别名工具落库时 kind 会变成库 kind（hsegment→trend-line、
  //   pct-line→fib-retracement），右键菜单标题必须反查回主人看到的工具名，否则会显示英文 kind。
  var DD_KIND_LABEL = {
    "trend-line": "线段", "trend-angle": "对称角度线", "fib-retracement": "百分比线",
    "ray": "射线", "rectangle": "矩形", "text": "文字", "horizontal-line": "水平线",
    "vertical-line": "垂直线", "circle": "圆", "ellipse": "椭圆",
    // 2026-11-08（主人）：工具改名为「区间成交量」，右键菜单标题跟着走
    "fixed-range-volume-profile": "区间成交量"
  };
  function _ddLabel(kind, obj) {
    // 优先用构造时打上的工具名（能区分「水平线段」与「线段」——两者库 kind 都是 trend-line）
    var t = obj && obj.__ddTool;
    if (t && DD_ALIAS[t]) return DD_ALIAS[t].label;
    return DD_KIND_LABEL[kind] || kind;
  }
  function _ddResolve(kind) {
    var a = DD_ALIAS[kind];
    return a ? a.base : kind;
  }

  // 把 pane 像素点 → 数据点（与库同口径：magnet 吸附 + 时间/价格双轴）
  function _ddDataAt(px) {
    try { return drawings.dataAt(px); } catch (e) { return null; }
  }
  // 用库的 finishPlacement 构造一条正式 drawing 对象（保证样式/派生字段与库一致）
  //   kind 传入的是**工具名**（可能是别名），这里解析成库 kind 后再做工具特有调整。
  function _ddBuild(kind, pts) {
    var LWD = window.LightweightChartsDrawing;
    if (!LWD || !LWD.finishPlacement) return null;
    var base = _ddResolve(kind);
    var p = pts;
    // 水平线段：末点价格拉平到首点（两端等高）；时间仍取拖到的位置 → 长度可控
    if (kind === "hsegment" && pts.length >= 2) {
      p = [{ time: pts[0].time, price: pts[0].price },
           { time: pts[1].time, price: pts[0].price }];
    }
    try {
      var sz = drawings.paneSize();
      var obj = LWD.finishPlacement(base, p, drawings.coords, { w: sz.w, h: sz.h });
      if (!obj) return null;
      // 补齐库默认样式：finishPlacement 对不同 kind 返回的 style 完整度不一致
      //   （实测 text 只回 fontSize 之类，缺 color → 渲染成黑色、在深色底上几乎看不见）。
      //   用 defaultStyleFor 兜底再叠加已有值，保证每条划线拿到的都是完整样式。
      if (LWD.defaultStyleFor) {
        try { obj.style = Object.assign({}, LWD.defaultStyleFor(base), obj.style || {}); } catch (e) {}
      }
      // 百分比线：换分层 + 让库按百分比渲染标签（关键：fibLevelsAsPercents）
      if (kind === "pct-line") {
        var pc = (obj.style && obj.style.color) || _ddPref("pct-line").color || "#4da3ff";
        obj.style = Object.assign({}, obj.style || {}, {
          levels: _ddPctLevels(pc),
          color: pc,
          fibLevelsAsPercents: true,   // 库读这个开关把 coeff 显示成百分比
          showCoeffs: true,
          showPrices: true,            // 定稿后 百分比 + 价位（对齐主人给的样式图）
          fillBackground: false,
          // 关键：不要向左右无限延伸 —— 段长必须等于拖拽的水平跨度（X 移动改段长）
          extendLeft: false,
          extendRight: false
        });
      }
      // 文字：先给一个可见的占位内容（库对空 text 画 faint 占位符），随后弹输入框
      if (kind === "text") {
        obj.text = "文字";
        // 文字默认用浅色：库默认色 #2962ff 在深色底上是「深蓝压深底」，13px 下几乎读不出来
        obj.style = Object.assign({}, obj.style || {}, {
          fontSize: 13,
          color: _ddPref("text").color || "#e6edf8"
        });
      }
      // 固定范围成交量分布（2026-10-26）：只接线，不自己实现分档。
      //   库内置 kind='fixed-range-volume-profile'（pointCount 2、isBbox）；样式全在 style.vp。
      //   库默认 vah/val 隐藏（volumeProfileDefaults 里 vah.visible=false/val.visible=false）→ 按要求打开；
      //   rows24 / vaVolume70 / poc 可见沿用库默认。
      if (base === "fixed-range-volume-profile") {
        obj.style = Object.assign({}, obj.style || {}, { vp: _ddVpStyle(base, obj.style, obj.points) });
      }
      obj.style = Object.assign({}, obj.style || {}, _ddPrefsFor(kind));   // 持久化偏好
      if (kind === "pct-line") {
        // 颜色优先级：偏好色 > 当前 style
        var cc = (obj.style && obj.style.color) || "#4da3ff";
        obj.style.levels = _ddPctLevels(cc);
      }
      obj.__ddTool = kind;       // 供右键菜单反查中文名（水平线段与线段共用一个库 kind）
      return obj;
    } catch (e) { return null; }
  }
  function _ddRedraw() {
    try { drawings.redraw(); } catch (e) {}
  }

  // 固定范围成交量分布样式（2026-10-26）：以库 volumeProfileDefaults() 为底，再叠持久化偏好。
  //   不改库本体；以后库改默认值时跟着变。vah/val 未显式配置过 → 打开（原版要求显示 VAH/VAL）。
  // 区间成交量柱体透明度（2026-11-08 主人提「每个划线工具的设置应该由它的属性决定」）：
  //   语义对齐矩形那个「透明度」控件 —— 数值是透明度百分比，**越大越淡**。
  //   库把 upColor/vaUpColor 直接当填充色用，没有全局 alpha 系数 ⇒ 透明度只能折算进颜色本身。
  var VP_TRANS_DEFAULT = 50;          // 50 = 不透明度 0.5（与改造前手写值等价）
  function _ddVpAlpha(pref) {
    var t = (pref && pref.vpTransparency != null) ? +pref.vpTransparency : VP_TRANS_DEFAULT;
    if (!isFinite(t)) t = VP_TRANS_DEFAULT;
    t = Math.max(0, Math.min(95, t));
    return (100 - t) / 100;
  }
  // 分档密度自适应（2026-11-11 主人：「用了一分钟，柱体不是应该更细吗」）：
  //   柱体粗细只由**价格分档数 rows** 决定，与数据周期无关。库默认 24 档，在 400px 高的框里
  //   一根约 17px——1 分钟再怎么准也看不出来。这里按**框内 K 线的实际高低所占像素高**定档
  //   （每档 ≈ VP_ROW_PX 像素），夹在 24–200；拿不到 K 线时退回按两锚点像素距离估。
  var VP_ROW_PX = 6;
  function _vpAutoRows(pts) {
    try {
      var c = drawings && drawings.coords;
      if (!c || !pts || pts.length < 2) return 0;
      var t0 = pts[0].time, t1 = pts[1].time, tmp;
      if (t0 > t1) { tmp = t0; t0 = t1; t1 = tmp; }
      var lo = Infinity, hi = -Infinity;
      if (lastBars && lastBars.length) {
        for (var i = 0; i < lastBars.length; i++) {
          var k = lastBars[i], t = lcTime(toTs(k.t));
          if (t == null || t < t0 || t > t1) continue;
          if (+k.l < lo) lo = +k.l;
          if (+k.h > hi) hi = +k.h;
        }
      }
      var y0, y1;
      if (isFinite(lo) && isFinite(hi) && hi > lo) {
        y0 = c.priceToY(hi); y1 = c.priceToY(lo);
      } else {
        y0 = c.priceToY(pts[0].price); y1 = c.priceToY(pts[1].price);
      }
      if (y0 == null || y1 == null || !isFinite(y0) || !isFinite(y1)) return 0;
      var h = Math.abs(y1 - y0);
      if (!(h > 0)) return 0;
      return Math.max(24, Math.min(200, Math.round(h / VP_ROW_PX)));
    } catch (e) { return 0; }
  }
  // 数据稳定分档（2026-11-12 主人报：缩放会改成交密集带/价值区）：
  //   分档数只由**画框的两个锚点价格**决定，不看屏幕像素 → 缩放/翻页/重开都不变。
  //   每档约 0.1% 价格（最低 0.01 元），夹在 24–200。
  function _vpStableRows(pts) {
    try {
      if (!pts || pts.length < 2) return 0;
      var hi = -Infinity, lo = Infinity, t0 = pts[0].time, t1 = pts[1].time;
      // 有锚点时间：按区间内真实 K 线高低定档（与区间成交量图使用的价格范围一致）
      if (t0 != null && t1 != null && lastBars && lastBars.length) {
        if (t0 > t1) { var tmp = t0; t0 = t1; t1 = tmp; }
        for (var i = 0; i < lastBars.length; i++) {
          var k = lastBars[i], t = lcTime(toTs(k.t));
          if (t == null || t < t0 || t > t1) continue;
          if (+k.l < lo) lo = +k.l;
          if (+k.h > hi) hi = +k.h;
        }
      }
      if (!(hi > lo)) {                    // 无时间范围（右键框）→ 用传入的两个价格
        var p0 = +pts[0].price, p1 = +pts[1].price;
        hi = Math.max(p0, p1); lo = Math.min(p0, p1);
      }
      if (!(hi > lo)) return 0;
      var bin = Math.max(0.01, hi * 0.001);
      return Math.max(24, Math.min(200, Math.round((hi - lo) / bin)));
    } catch (e) { return 0; }
  }
  // 光标 x 落在哪根 K 线的“带宽”内就返回哪根（左右边界同理，2026-11-13 夏天）。
  //   不用 coordinateToLogical 直接 round：不同周期/缩放下它可能把边界判到前一根。
  function _barIndexAtX(x, ts, n) {
    try {
      if (!ts || !(n > 0)) return null;
      var lg = ts.coordinateToLogical(x);
      if (lg == null) return null;
      var i = Math.max(0, Math.min(n - 1, Math.round(lg)));
      var ci = ts.logicalToCoordinate(i);
      if (ci == null) return i;
      var xp = i > 0 ? ts.logicalToCoordinate(i - 1) : null;
      var xn = i < n - 1 ? ts.logicalToCoordinate(i + 1) : null;
      var half = 0;
      if (xp != null) half = Math.abs(ci - xp) / 2;
      if (xn != null) { var h2 = Math.abs(xn - ci) / 2; if (!(half > 0) || h2 < half) half = h2; }
      if (!(half > 0)) return i;
      if (x < ci - half && i > 0) i--;
      else if (x > ci + half && i < n - 1) i++;
      return i;
    } catch (e) { return null; }
  }
  var _vpLineCache = {}, _vpLineEpoch = 0;
  // 价值区统一读法（2026-11-13 夏天口径）：
  //   细档只负责画柱；POC/VAH/VAL 在“统计档"上读：带宽=区间跨度/40（下限一个最小报价单位，上限跨度/15）。
  //   三个入口（区间成交量划线、右键框、锁图标）都调这里，不许各算各的。
  function _vpReadStat(bars, lo, hi, vaPct, pip) {
    try {
      lo = +lo; hi = +hi;
      if (!(hi > lo) || !bars || !bars.length) return null;
      var span = hi - lo;
      var bw = span / 40;
      var minBw = Math.max(1e-9, +pip || 0.01);
      var maxBw = span / 15;
      bw = Math.max(minBw, Math.min(maxBw, bw));
      var rows = Math.max(1, Math.ceil(span / bw - 1e-9));
      var step = span / rows;
      var vols = new Array(rows);
      for (var i = 0; i < rows; i++) vols[i] = 0;
      var total = 0;
      for (var j = 0; j < bars.length; j++) {
        var b = bars[j], v = +b.volume || 0;
        if (!(v > 0)) continue;
        var bl = +b.low, bh = +b.high;
        if (!(bh >= bl)) continue;
        bl = Math.max(lo, Math.min(hi, bl));
        bh = Math.max(lo, Math.min(hi, bh));
        if (!(bh >= bl)) continue;
        var k1 = Math.max(0, Math.min(rows - 1, Math.floor((bl - lo) / step)));
        var k2 = Math.max(0, Math.min(rows - 1, Math.floor((bh - lo) / step)));
        var bspan = bh - bl;
        if (!(bspan > 0)) { vols[k1] += v; total += v; continue; }
        for (var k = k1; k <= k2; k++) {
          var a = lo + k * step, z = a + step;
          var ov = Math.min(bh, z) - Math.max(bl, a);
          if (ov > 0) { var vv = v * ov / bspan; vols[k] += vv; total += vv; }
        }
      }
      if (!(total > 0)) return null;
      var poc = 0, maxV = 0;
      for (i = 0; i < rows; i++) if (vols[i] > maxV) { maxV = vols[i]; poc = i; }
      var pct = Math.max(1, Math.min(100, +vaPct || 70));
      var from = poc, to = poc, cum = vols[poc], target = total * pct / 100;
      while (cum < target && (from > 0 || to < rows - 1)) {
        var upV = to < rows - 1 ? vols[to + 1] : -1;
        var dnV = from > 0 ? vols[from - 1] : -1;
        if (upV >= dnV) { to++; cum += upV; } else { from--; cum += dnV; }
      }
      while (from < poc && !(vols[from] > 0)) from++;
      while (to > poc && !(vols[to] > 0)) to--;
      return {
        poc: lo + (poc + 0.5) * step,
        vah: lo + (to + 1) * step,
        val: lo + from * step,
        vaCum: cum, vaTarget: target, total: total, rows: rows, step: step, pocIdx: poc, fromIdx: from, toIdx: to
      };
    } catch (e) { return null; }
  }
  // 区间内“有成交量的日线 K 线”价格范围（分钟量在这个范围内摊）
  function _vpDailyRange(t0, t1) {
    var lo = Infinity, hi = -Infinity;
    for (var i = 0; lastBars && i < lastBars.length; i++) {
      var b = lastBars[i], t = lcTime(toTs(b.t));
      if (t == null || t < t0 || t > t1) continue;
      if (!(+b.v > 0)) continue;
      if (+b.l < lo) lo = +b.l;
      if (+b.h > hi) hi = +b.h;
    }
    return (hi > lo) ? { lo: lo, hi: hi } : null;
  }
  // 区间成交量三条价值区线的价格（与库的算法同口径：区间内 K 线、按档摊量、vaVolume 扩价值区）
  function _vpLinesFor(d) {
    try {
      if (!d || d.kind !== "fixed-range-volume-profile" || !d.points || d.points.length < 2) return null;
      var vp = (d.style && d.style.vp) || {};
      var rows = +vp.rows || _vpStableRows(d.points) || 24;
      rows = Math.max(4, Math.min(200, rows));
      var vaPct = (vp.vaVolume != null) ? Math.max(1, Math.min(100, +vp.vaVolume)) : 70;
      var t0 = +d.points[0].time, t1 = +d.points[1].time;
      if (!(t0 > 0) || !(t1 > 0)) return null;
      if (t0 > t1) { var tmp = t0; t0 = t1; t1 = tmp; }
      var tr = _vpTraceStart("vpLines", null, null, t0, t1, false);
      var key = [d.id, rows, vaPct, (cur && cur.code) || "", _vpLineEpoch].join("|");
      var now = Date.now(), hit = _vpLineCache[key];
      if (hit && now - hit.at < 400) return hit.val;
      var arr = _vpBarsInRange(t0, t1, false), i, j;
      var dr = _vpDailyRange(t0, t1);
      tr.srcN = arr.length; tr.srcMin = arr.filter(function (q7) { return q7.m === 1; }).length;
      if (!arr.length || !dr) { _vpLineCache[key] = { at: now, val: null }; return null; }
      var rd = _vpReadStat(arr, dr.lo, dr.hi, vaPct, 0.01);
      if (!rd) { _vpLineCache[key] = { at: now, val: null }; return null; }
      var out = { poc: rd.poc, vah: rd.vah, val: rd.val, lo: dr.lo, hi: dr.hi, statRows: rd.rows, statStep: rd.step, vaCum: rd.vaCum, vaTarget: rd.vaTarget };
      tr.pLo = dr.lo; tr.pHi = dr.hi; tr.bins = rd.rows; tr.total = rd.total == null ? null : rd.total; tr.gran = "line"; tr.ok = true;
      _vpLineCache[key] = { at: now, val: out };
      return out;
    } catch (e) { return null; }
  }

  function _ddVpStyle(kind, style, pts) {
    var LWD = window.LightweightChartsDrawing;
    var base = null;
    try { base = (LWD && LWD.volumeProfileDefaults) ? LWD.volumeProfileDefaults(kind) : null; } catch (e) { base = null; }
    if (!base) base = { rows: 24, volume: "upDown", vaVolume: 70, placement: "left",
      upColor: "rgba(38, 198, 218, 0.5)", downColor: "rgba(236, 64, 122, 0.5)",
      vaUpColor: "rgba(38, 198, 218, 0.75)", vaDownColor: "rgba(236, 64, 122, 0.75)",
      poc: { visible: true }, vah: { visible: true }, val: { visible: true }, boxColor: "rgba(38, 198, 218, 0.05)" };
    var pref = _ddPref(kind) || {};
    var out = Object.assign({}, base);
    // 校色：库默认青/粉在深色底上偏弱，换成主题涨跌色的半透明版（VA 区更亮）
    var up = (pal || {}).up || "#ff5b5b", dn = (pal || {}).down || "#35c97f";
    var a = _ddVpAlpha(pref), va = Math.min(1, +(a * 1.5).toFixed(3));   // 价值区保持比普通档亮
    out.upColor = hexToRgba(up, a); out.downColor = hexToRgba(dn, a);
    out.vaUpColor = hexToRgba(up, va); out.vaDownColor = hexToRgba(dn, va);
    // 框选范围底色（2026-11-08 主人：原来 0.04 几乎看不见）—— 颜色与透明度由设置面板给
    var boxColor = pref.vpBoxColor || up;
    var boxT = (pref.vpBoxTransparency != null) ? +pref.vpBoxTransparency : 90;
    if (!isFinite(boxT)) boxT = 90;
    boxT = Math.max(0, Math.min(100, boxT));
    out.boxColor = hexToRgba(boxColor, (100 - boxT) / 100);
    // 价值区三条线（POC / VAH / VAL）：线宽由偏好给，未设过 = 库默认 2
    var lw = (pref.vpLineWidth != null) ? Math.max(1, Math.min(4, Math.round(+pref.vpLineWidth) || 2)) : 2;
    // 坑（实测）：库 volumeProfileDefaults 里 vah.visible=false / val.visible=false，
    //   写 Object.assign({visible:true}, base.vah) 会被库默认值反向覆盖成 false
    //   ⇒ 必须把 visible / width 放到**最后一个**写入。
    // 2026-11-08 主人：三条线原先写死 #DBDBDB，浅色主题上是白线看不清 —— 改跟主题前景色（--fg）走。
    var vpLine = (pal || {}).white || "#DBDBDB";
    out.poc = Object.assign({}, base.poc || {}, { visible: true, width: lw, color: vpLine, style: "solid" });
    out.vah = Object.assign({}, base.vah || {}, { visible: true, width: lw, color: vpLine, style: "solid" });
    out.val = Object.assign({}, base.val || {}, { visible: true, width: lw, color: vpLine, style: "solid" });
    if (pref.vahVisible != null) out.vah.visible = !!pref.vahVisible;
    if (pref.valVisible != null) out.val.visible = !!pref.valVisible;
    if (pref.pocVisible != null) out.poc.visible = !!pref.pocVisible;
    // 分档密度：柱体细不细看这里；2026-11-12 起改为**只按锚点价格**定档（像素无关），
    //   否则缩放会重算 rows → 成交密集带/价值区跟着变。
    if (pref.rows != null) out.rows = Math.max(4, Math.min(200, +pref.rows || 24));
    else {
      var _stableRows = _vpStableRows(pts);
      if (_stableRows) out.rows = _stableRows;
    }
    if (pref.vaVolume != null) out.vaVolume = Math.max(1, Math.min(100, +pref.vaVolume || 70));
    return out;
  }
  // 数据到位后把分档数归一为「数据稳定档」：只由区间内 K 线高低决定，缩放不变。
  //   （2026-11-12 主人报：缩放会改成交密集带/价值区 → 像素定档改成数据定档）
  function _ddSyncVpRows() {
    if (!drawings || !lastKd || !lastKd.length) return;
    var pref = _ddPref("fixed-range-volume-profile") || {};
    if (pref.rows != null) return;            // 用户自己设过 rows → 不覆盖
    var list = [];
    try { list = drawings.drawings() || []; } catch (e) { return; }
    for (var i = 0; i < list.length; i++) {
      var d = list[i];
      if (!d || d.kind !== "fixed-range-volume-profile" || !d.points) continue;
      var want = _vpStableRows(d.points);
      if (!want) continue;
      var vp = (d.style && d.style.vp) || {};
      if (+vp.rows === want) continue;
      try {
        drawings.update(Object.assign({}, d, { style: Object.assign({}, d.style || {}, {
          vp: Object.assign({}, vp, { rows: want }) }) }));
      } catch (e) { /* 单条失败不影响其它 */ }
    }
  }

  // ---- 对称角度线（2026-10-19 主人给样式图）----
  //   形态：顶点 apex + 拖出的臂端点 b ⇒ 一条臂；b 关于「过 apex 的竖直轴」镜像 ⇒ 第二条臂；
  //         再叠一条过 apex 的整列竖直轴。两条臂都按射线向延伸方向无限延长。
  //   为什么按 bar index 镜像而不是翻时间：X 轴按 bar 序号等距排布，周末/停牌让时间不等距，
  //   直接翻时间会左右不等宽；按 bar index 翻才是视觉对称。
  var _ddSymGroups = {};   // gid → {ids:[臂A, 臂B, 竖轴], a, b, color, width}
  var _ddSymSeq = 0;

  function _ddMirrorPoint(a, b) {
    var c = drawings.coords;
    var ia = null, ib = null;
    try { ia = c.timeToBarIndex(a.time); ib = c.timeToBarIndex(b.time); } catch (e) {}
    if (ia == null || ib == null) return { time: 2 * a.time - b.time, price: b.price };
    var t = null;
    try { t = c.barIndexToTime(Math.round(2 * ia - ib)); } catch (e) {}
    return { time: t == null ? (2 * a.time - b.time) : t, price: b.price };
  }

  function _ddSymKind() {
    var LWD = window.LightweightChartsDrawing;
    var has = function (k) { return !!(LWD && LWD.OVERLAY_SPECS && LWD.OVERLAY_SPECS[k]); };
    return { arm: has("ray") ? "ray" : "trend-line", axis: has("vertical-line") ? "vertical-line" : null };
  }

  function _ddAddSym(a, b, gidIn) {
    var LWD = window.LightweightChartsDrawing;
    if (!LWD || !LWD.finishPlacement) return null;
    var kk = _ddSymKind();
    var sz = drawings.paneSize();
    var W = { w: sz.w, h: sz.h };
    var m = _ddMirrorPoint(a, b);
    var gid = gidIn || ("sym_" + (++_ddSymSeq));
    var pf = _ddPrefsFor("trend-angle");
    var color = pf.color || "#4da3ff", width = pf.lineWidth || pf.width || 1;

    var mk = function (kind, pts) {
      var o = null;
      try { o = LWD.finishPlacement(kind, pts, drawings.coords, W); } catch (e) {}
      return o;
    };
    var armA = mk(kk.arm, [a, b]);
    if (!armA) return null;
    armA.style = Object.assign({}, armA.style || {}, { color: color, lineWidth: width, width: width });

    armA.__ddTool = "trend-angle";
    var ids = [];
    try { ids.push(drawings.add(armA)); } catch (e) { return null; }

    var armB = mk(kk.arm, [a, m]);
    if (armB) {
      armB.style = Object.assign({}, armB.style || {}, { color: color, lineWidth: width, width: width });
      armB.__ddTool = "trend-angle";
      try { ids.push(drawings.add(armB)); } catch (e) {}
    }
    _ddSymGroups[gid] = { ids: ids, a: { time: a.time, price: a.price },
                          b: { time: b.time, price: b.price }, color: color, width: width };
    return { gid: gid, id: ids[0], count: ids.length };
  }

  function _ddSymGroupOf(id) {
    var keys = Object.keys(_ddSymGroups);
    for (var i = 0; i < keys.length; i++) {
      if (_ddSymGroups[keys[i]].ids.indexOf(id) >= 0) return keys[i];
    }
    return null;
  }

  // 拖动任一臂 → 反算另一臂与竖轴（鼠标按住期间每帧同步，松手后再对一次）
  function _ddSymSync() {
    var keys = Object.keys(_ddSymGroups);
    for (var gi = 0; gi < keys.length; gi++) {
      var gid = keys[gi], g = _ddSymGroups[gid];
      var o0 = null, o1 = null;
      try { o0 = drawings.get(g.ids[0]); } catch (e) {}
      try { o1 = drawings.get(g.ids[1]); } catch (e) {}
      if (!o0) { delete _ddSymGroups[gid]; continue; }   // 已被删 → 清登记
      var src = null;
      var arms = [o0, o1];
      for (var k = 0; k < arms.length; k++) {
        var o = arms[k];
        if (!o || !o.points || o.points.length < 2) continue;
        var p0 = o.points[0], p1 = o.points[1];
        var same = Math.abs(p0.time - g.a.time) < 1e-6 && Math.abs(p1.time - g.b.time) < 1e-6 &&
                   Math.abs(p0.price - g.a.price) < 1e-9 && Math.abs(p1.price - g.b.price) < 1e-9;
        if (!same) { src = o; break; }
      }
      if (!src) continue;
      var A = src.points[0], B = src.points[1];
      var M = _ddMirrorPoint(A, B);
      var other = (src === o0) ? o1 : o0;
      if (other) {
        try { drawings.update(Object.assign({}, other, { points: [{ time: A.time, price: A.price },
                                                                 { time: M.time, price: M.price }] })); } catch (e) {}
      }
      g.a = { time: A.time, price: A.price };
      g.b = { time: B.time, price: B.price };
    }
  }

  function _ddSymRemove(gid) {
    var g = _ddSymGroups[gid];
    if (!g) return 0;
    var n = 0;
    g.ids.forEach(function (x) {
      try { drawings.remove(x); n++; } catch (e) {}
    });
    delete _ddSymGroups[gid];
    return n;
  }

  // 预览：复用库自己的 pending/cursor 状态（这正是它「点击放置」时渲染半成品的路径）。
  //   前置条件（实测踩到）：库的 previewScene 需要 this.spec 非空 —— 它在 setTool(kind) 时设入。
  //   我们在 pointerdown 捕获阶段拦下库逻辑，spec 仍保留；但若用户中途切工具/取消，spec 会清空，
  //   所以每次预览前显式确认 spec 在位（缺则按当前工具补设），否则预览会静默不渲染。
  function _ddPreviewOn() {
    var d = drawings;
    if (!d || !_ddState) return;
    if (!d.spec) {
      try { d.setTool(_ddResolve(_ddState.kind)); } catch (e) {}
      if (!d.spec) return;                       // 补设失败 → 放弃预览（不影响落库）
    }
    d.pending = [_ddState.a];
    // 水平线段（2026-10-19 主人）：预览阶段就要是水平的，不能先斜着、松开才变平。
    //   做法：把游标的 y 钉在起点 y 上 → 预览线 a→cursor 天然水平，与落库后的样子一致。
    if (_ddState.kind === "hsegment") {
      d.cursor = { x: _ddState.curPx.x, y: _ddState.aPx.y };
    } else {
      d.cursor = _ddState.curPx;
    }
    _ddRedraw();
  }
  function _ddPreviewOff() {
    if (drawings) { drawings.pending = []; drawings.cursor = null; }
  }

  // 库的预览（previewScene）用的是 **spec 默认样式**（Ft(kind)），我们的工具样式（别名、
  //   偏好色、百分比分层）在预览里全都丢失 —— 这就是「百分比线预览样式不对」的根因。
  //   库导出了 setDefaultStyleOverride，可在 Ft() 里注入按 kind 的样式片段 → 预览直接套用。
  //   只在当前激活的工具上生效，避免污染其它 kind。
  var _ddHookInstalled = false;
  function _ddInstallStyleHook() {
    var LWD = window.LightweightChartsDrawing;
    if (_ddHookInstalled || !LWD || !LWD.setDefaultStyleOverride) return;
    _ddHookInstalled = true;
    LWD.setDefaultStyleOverride(function (kind) {
      var tool = _ddTool || (_ddState && _ddState.kind) || null;
      if (!tool || _ddResolve(tool) !== kind) return {};
      var out = _ddPrefsFor(tool);
      if (tool === "pct-line") {
        var c = out.color || "#4da3ff";
        out.color = c;
        out.levels = _ddPctLevels(c);
        out.fibLevelsAsPercents = true;
        out.extendLeft = false;
        out.extendRight = false;
        out.fillBackground = false;
        out.showCoeffs = true;
        out.showPrices = false;   // 预览阶段只显示百分比（主人 2026-10-19）
      }
      return out;
    });
  }

  function bindDragDraw() {
    var host = $("klineChart");
    if (!host || host.__ddBound) return;
    host.__ddBound = true;
    _ddInstallStyleHook();

    // 捕获阶段抢在库的 onPointerDown 之前：工具激活时接管两锚点类的「按下」
    host.addEventListener("pointerdown", function (e) {
      window.__ddDebug = { hit: 'pointerdown', button: e.button, tool: _ddTool };
      if (e.button !== 0) return;                 // 只认左键（右键留给测距/菜单）
      var kind = _ddTool;                         // 用「工具名」而非库 kind（别名需要自己处理）
      if (!kind) return;                          // 未选工具 → 交给库做选中/拖动
      var LWD = window.LightweightChartsDrawing;
      var baseKind = _ddResolve(kind);
      var spec = LWD && LWD.OVERLAY_SPECS && LWD.OVERLAY_SPECS[baseKind];
      window.__ddDebug.spec = !!spec;
      window.__ddDebug.baseKind = baseKind;
      if (!spec) return;
      // 变长/手绘类不接管（保留库原生多点交互）
      if (spec.variableLength || spec.freehand) return;
      var sz = drawings.paneSize();
      var px = drawings.panePoint(e);
      // 越界检查口径（2026-10-19 修）：paneSize() 返回的是**主图 pane** 的尺寸，
      //   而 panePoint() 的 y 是相对整个图表容器顶部的 —— 两者不同源，直接比会误杀。
      //   实测：chart 高 815、paneSize().h=353（主图窗），点在 y=573 处被误判越界 → 文字工具放不上去。
      //   改为按**容器实际尺寸**判界（panePoint 的 x 已扣掉左轴宽，故 x 仍用 sz.w 合理）。
      var hostRect = host.getBoundingClientRect();
      if (!px || px.x < 0 || px.x > hostRect.width || px.y < 0 || px.y > hostRect.height) return;
      // 2026-10-19：划线锚点必须落在**主图窗**内。若允许点在副图（成交量/指标区），
      //   priceToY 会按副图刻度换算 → 得到一个远在价格区之外的价（实测：点 y=570 得到 price 10.85，
      //   而当时价格区 13~15），画出来的线跑到图外、看着像"没生效"。
      var pb = _rmPaneBounds();
      if (pb && (px.y < pb.top || px.y > pb.bottom)) {
        setStatus("请在主图区划线（副图区不接收锚点）");
        return;
      }

      var d0 = _ddDataAt(px);
      window.__ddDebug.d0 = !!d0;
      window.__ddDebug.px = px;
      if (!d0) return;
      e.stopPropagation();                        // 关键：拦住库的 placementClick
      e.preventDefault();
      var aPx = { x: px.x, y: px.y };
      var prevMagnet = (drawings.opts && drawings.opts.magnet) || "weak";   // 先存，再切换
      if (kind === "hsegment") {
        // 水平线段（2026-10-19 主人报 bug「终点会被吸附」）：
        //   ① 库默认 magnet=weak，dataAt 会把价格吸附到最近 K 线的 OHLC，
        //      预览端点因此被拉到别的价位、线就不平了；水平线段的高度只由起点决定，
        //      吸附对它是纯干扰 → 拖动期间临时关掉 magnet，结束后恢复。
        //   ② 起点价格被吸附后，像素 y 要按吸附后的价格重算，预览才不会有一像素级倾斜。
        try {
          if (drawings.setMagnet) drawings.setMagnet("off");
          var y2 = drawings.coords && drawings.coords.priceToY ? drawings.coords.priceToY(d0.price) : null;
          if (y2 != null && isFinite(y2)) aPx.y = y2;
        } catch (err) {}
      }
      _ddState = { kind: kind, a: d0, aPx: aPx, curPx: { x: px.x, y: px.y },
                   moved: false, magnet: prevMagnet };
      // 单点类：按下即完成（水平线/垂直线等没有第二点可拖）
      if ((spec.pointCount || 2) <= 1) {
        var one = _ddBuild(kind, [d0]);
        var addedId = null;
        if (one) {
          try { addedId = drawings.add(one); } catch (err) { addedId = null; }
        }
        try { drawings.setTool(null); } catch (err) {}
        _ddTool = null;
        document.querySelectorAll("#kToolPanel .k-draw").forEach(function (x) { x.classList.remove("on"); });
        _ddState = null;
        if (addedId && kind === "text") _ddEditText(addedId);   // 文字工具：放好后立即弹输入框
        setStatus(addedId ? (kind === "text" ? "文字已放置" : "划线已放置")
                          : "划线未完成（构造失败）");
        return;
      }
      _ddPreviewOn();
      try { host.setPointerCapture(e.pointerId); } catch (err) {}
    }, true);

    host.addEventListener("pointermove", function (e) {
      if (!_ddState) return;
      var px = drawings.panePoint(e);
      if (!px) return;
      _ddState.curPx = { x: px.x, y: px.y };
      if (!_ddState.moved) {
        var dx = px.x - _ddState.aPx.x, dy = px.y - _ddState.aPx.y;
        if (Math.hypot(dx, dy) >= DD_MIN_PX) _ddState.moved = true;
      }
      _ddPreviewOn();   // 首帧就出预览（未过阈值时两点重合，视觉上只是一个点，不影响）
    }, true);

    // 拖动已有划线的锚点时（库接管，工具未激活）→ 同步对称角度线的镜像臂。
    //   注册在同层冒泡阶段：库的处理器先更新 points，这里读到的是本帧最新值。
    host.addEventListener("pointermove", function () {
      if (_ddState) return;                 // 正在画新图，交给预览逻辑
      if (!Object.keys(_ddSymGroups).length) return;
      _ddSymSync();
    });
    host.addEventListener("pointerup", function () {
      if (Object.keys(_ddSymGroups).length) _ddSymSync();
    });

    var restoreMagnet = function (st) {
      try { if (st && st.magnet && drawings.setMagnet) drawings.setMagnet(st.magnet); } catch (err) {}
    };
    var finish = function (e) {
      if (!_ddState) return;
      var st = _ddState; _ddState = null;
      _ddPreviewOff();
      restoreMagnet(st);
      try { host.releasePointerCapture(e.pointerId); } catch (err) {}
      if (!st.moved) {                            // 位移过小：不落库，保留工具供下次使用
        _ddRedraw();
        setStatus("划线：按住左键拖动确定范围");
        return;
      }
      var px = drawings.panePoint(e) || st.curPx;
      var b = _ddDataAt(px);
      if (!b) { _ddRedraw(); setStatus("划线未完成（落点无效）"); return; }
      if (st.kind === "trend-angle") {              // 对称角度线：两臂 + 竖轴
        var sym = _ddAddSym(st.a, b);
        try { drawings.setTool(null); } catch (err) {}
        _ddTool = null;
        document.querySelectorAll("#kToolPanel .k-draw").forEach(function (x) { x.classList.remove("on"); });
        setStatus(sym ? ("对称角度线已完成（" + sym.count + " 部件）") : "对称角度线未完成（构造失败）");
        return;
      }
      var obj = _ddBuild(st.kind, [st.a, b]);
      if (!obj) { _ddRedraw(); setStatus("划线未完成（构造失败）"); return; }
      try { drawings.add(obj); } catch (err) { _ddRedraw(); setStatus("划线失败：" + err.message); return; }
      try { drawings.setTool(null); } catch (err) {}
      _ddTool = null;
      document.querySelectorAll("#kToolPanel .k-draw").forEach(function (x) { x.classList.remove("on"); });
      setStatus("划线已完成");
    };
    host.addEventListener("pointerup", finish, true);
    host.addEventListener("pointercancel", function () {
      if (!_ddState) return;
      restoreMagnet(_ddState);
      _ddState = null; _ddPreviewOff(); _ddRedraw();
    }, true);

    // ---- 拖动已有划线时临时关 magnet（2026-11-08 主人：「区间成交量微调时拖动方向很反直觉」）----
    //   根因：库默认 magnet=weak —— 拖锚点时价格被**吸附到最近 K 线的 OHLC**。
    //   微调幅度本来就小，一吸附就跳过目标价位（鼠标往上、价格粘在下方那根 K 线的低点），看起来像往反方向跑。
    //   第一次画走的是本地预览（跟像素走），所以只有「微调」才暴露。
    //   只对区间成交量关：它要的是**范围**，不需要价格精度；趋势线/百分比线仍保留吸附（对齐高低点有用）。
    var _ddMagnetSaved = null;
    host.addEventListener("pointerdown", function (e) {
      if (_ddTool || _ddState) return;               // 正在画新图 → 交给预览逻辑
      var hit = null;
      try { hit = drawings.hitTopmost(drawings.panePoint(e)); } catch (err) { hit = null; }
      var kk = hit && hit.drawing && hit.drawing.kind;
      if (kk !== "fixed-range-volume-profile") return;
      _ddMagnetSaved = (drawings.opts && drawings.opts.magnet) || "weak";
      try { if (drawings.setMagnet) drawings.setMagnet("off"); } catch (err) {}
    }, true);
    var _ddMagnetReset = function () {
      if (_ddMagnetSaved == null) return;
      try { if (drawings.setMagnet) drawings.setMagnet(_ddMagnetSaved); } catch (err) {}
      _ddMagnetSaved = null;
    };
    host.addEventListener("pointerup", _ddMagnetReset, true);
    host.addEventListener("pointercancel", _ddMagnetReset, true);

    // ---- 右键：已有划线的「设置 / 删除」菜单（未命中划线则不拦截，交给测距/面板菜单）----
    host.addEventListener("contextmenu", function (e) {
      var hit = null;
      try { hit = drawings.hitTopmost(drawings.panePoint(e)); } catch (err) {}
      if (!hit) return;                           // 空白处右键 → 保留右键测距
      e.preventDefault(); e.stopPropagation();
      var id = hit.drawing.id, kind = hit.drawing.kind;
      _ddOpenMenu(e, id, kind);
    }, true);
  }

  // 划线右键菜单（临时预览版：设置颜色/线宽 + 删除；完整样式面板后续补）
  function _ddOpenMenu(ev, id, kind) {
    var m = document.getElementById("ddMenu");
    if (!m) {
      m = document.createElement("div");
      m.id = "ddMenu"; m.className = "dd-menu";
      document.body.appendChild(m);
    }
    var cur = null;
    try { cur = drawings.get(id); } catch (e) {}
    var color = (cur && cur.style && cur.style.color) || "#4da3ff";
    var width = (cur && cur.style && cur.style.lineWidth) || 1;
    var swatch = function (c) {
      return '<button class="dd-sw" data-c="' + c + '" style="background:' + c + '" title="' + c + '"></button>';
    };
    // 填充（2026-10-19 主人）：矩形（及同类色块）的内部颜色与透明度可调。
    var fillKinds = { rectangle: 1, circle: 1, ellipse: 1, "ray-rect": 1 };
    var canFill = !!fillKinds[kind];
    var fillColor = (cur && cur.style && cur.style.backgroundColor) || "#9c27b0";
    var trans = (cur && cur.style && cur.style.transparency != null) ? cur.style.transparency : 80;
    // 矩形（2026-10-19 主人）：边框色与填充色保持一致 → 只留一个「颜色」控件（同时写 color
    //   与 backgroundColor，见 _ddStyle），另给「透明度」。
    var fillBlock = canFill ? (
      '<div class="dd-row"><span class="dd-k">透明度</span><span class="dd-widths">' +
        [40, 60, 80, 95].map(function (v) {
          return '<button class="dd-t' + (v === trans ? " on" : "") + '" data-t="' + v + '">' + v + "</button>";
        }).join("") +
      "</span></div>" +
      '<div class="dd-tip">边框与填充同色</div>'
    ) : "";
    var symGid = _ddSymGroupOf(id);
    // 对称角度线的部件 kind 是 ray / vertical-line —— 标题按「整组」显示，避免读成「射线」
    var titleLabel = symGid ? "对称角度线" : _ddLabel(kind, cur);
    // 2026-11-08（主人）：设置项跟工具属性走。区间成交量没有「边框线/单色」概念——
    //   颜色是涨跌两色（柱体），线宽只存在于价值区那三条线上，故给专属三块：
    //   柱体透明度 / 价值区线开关 / 价值区线宽度。
    var isVp = (kind === "fixed-range-volume-profile");
    var styleBlock;
    if (isVp) {
      var vpCur = (cur && cur.style && cur.style.vp) || {};
      var vpPref = _ddPref("fixed-range-volume-profile");
      var vpT = (vpPref.vpTransparency != null) ? +vpPref.vpTransparency : 50;
      var vpW = (vpPref.vpLineWidth != null) ? +vpPref.vpLineWidth : 2;
      var vpBoxT = (vpPref.vpBoxTransparency != null) ? +vpPref.vpBoxTransparency : 90;
      var vpBoxC = vpPref.vpBoxColor || "#ff5b5b";
      var vpOn = function (k) { return !(vpCur[k] && vpCur[k].visible === false); };
      styleBlock =
        '<div class="dd-row"><span class="dd-k" style="flex:0 0 auto">柱体透明度</span><span class="dd-widths">' +
          [30, 50, 70, 90].map(function (v) {
            return '<button class="dd-t' + (v === vpT ? " on" : "") + '" data-vt="' + v + '">' + v + "</button>";
          }).join("") +
        "</span></div>" +
        '<div class="dd-tip" style="padding-left:0">数值越大越淡</div>' +
        '<div class="dd-row"><span class="dd-k">框背景</span><span class="dd-colors">' +
          ["#ff5b5b", "#4da3ff", "#b07bff", "#35c97f", "#9aa4b2"].map(function (c) {
            return '<button class="dd-sw' + (c === vpBoxC ? " on" : "") + '" data-bc="' + c + '" style="background:' + c + '" title="' + c + '"></button>';
          }).join("") +
        "</span></div>" +
        '<div class="dd-row"><span class="dd-k">框透明度</span><span class="dd-widths">' +
          [50, 70, 85, 90].map(function (v) {
            return '<button class="dd-t' + (v === vpBoxT ? " on" : "") + '" data-bt="' + v + '">' + v + "</button>";
          }).join("") +
        "</span></div>" +
        '<div class="dd-row"><span class="dd-k" style="flex:0 0 auto">价值区线</span><span class="dd-widths">' +
          [["poc", "POC"], ["vah", "VAH"], ["val", "VAL"]].map(function (it) {
            return '<button class="dd-t dd-vl' + (vpOn(it[0]) ? " on" : "") + '" data-vl="' + it[0] + '">' + it[1] + "</button>";
          }).join("") +
        "</span></div>" +
        '<div class="dd-tip" style="padding-left:0">POC＝成交最密价位；VAH/VAL＝价值区上下沿（70% 成交量）</div>' +
        '<div class="dd-row"><span class="dd-k">线宽</span><span class="dd-widths">' +
          [1, 2, 3].map(function (w) {
            return '<button class="dd-w' + (w === vpW ? " on" : "") + '" data-vw="' + w + '">' + w + "</button>";
          }).join("") +
        "</span></div>";
    } else {
      styleBlock =
        '<div class="dd-row"><span class="dd-k">颜色</span><span class="dd-colors">' +
          ["#4da3ff", "#ffd166", "#ff5b5b", "#35c97f", "#b07bff", "#ffffff"].map(swatch).join("") +
        "</span></div>" +
        '<div class="dd-row"><span class="dd-k">线宽</span><span class="dd-widths">' +
          [1, 2, 3].map(function (w) {
            return '<button class="dd-w' + (w === width ? " on" : "") + '" data-w="' + w + '">' + w + "</button>";
          }).join("") +
        "</span></div>";
    }
    m.innerHTML =
      '<div class="dd-hd">划线设置 · ' + esc(titleLabel) + '</div>' +
      styleBlock +
      fillBlock +
      '<div class="dd-sep"></div>' +
      (kind === "text" ? '<button class="dd-edit">编辑文字</button>' : '') +
      '<button class="dd-del">' + (symGid ? "删除整条对称线" : "删除划线") + '</button>';
    m.style.left = ev.clientX + "px";
    m.style.top = ev.clientY + "px";
    m.hidden = false;
    var r = m.getBoundingClientRect();
    if (r.right > window.innerWidth - 8) m.style.left = Math.max(8, window.innerWidth - r.width - 8) + "px";
    if (r.bottom > window.innerHeight - 8) m.style.top = Math.max(8, window.innerHeight - r.height - 8) + "px";

    m.querySelectorAll(".dd-sw[data-c]").forEach(function (b) {
      b.onclick = function () { _ddStyle(id, { color: b.dataset.c }); m.hidden = true; };
    });
    m.querySelectorAll(".dd-w[data-w]").forEach(function (b) {
      b.onclick = function () { _ddStyle(id, { lineWidth: +b.dataset.w }); m.hidden = true; };
    });
    // 区间成交量专属块：写 style.vp（不是顶层 style），且不关菜单——可连着改几项
    m.querySelectorAll(".dd-t[data-vt]").forEach(function (b) {
      b.onclick = function () {
        var v = +b.dataset.vt;
        m.querySelectorAll(".dd-t[data-vt]").forEach(function (x) { x.classList.toggle("on", x === b); });
        _ddVpPatch(id, { vpTransparency: v });
      };
    });
    m.querySelectorAll(".dd-vl").forEach(function (b) {
      b.onclick = function () {
        var on = !b.classList.contains("on");
        b.classList.toggle("on", on);
        var k = b.dataset.vl;
        var patch = {};
        patch[k === "poc" ? "pocVisible" : (k === "vah" ? "vahVisible" : "valVisible")] = on;
        _ddVpPatch(id, patch);
      };
    });
    m.querySelectorAll(".dd-sw[data-bc]").forEach(function (b) {
      b.onclick = function () {
        m.querySelectorAll(".dd-sw[data-bc]").forEach(function (x) { x.classList.toggle("on", x === b); });
        _ddVpPatch(id, { vpBoxColor: b.dataset.bc });
      };
    });
    m.querySelectorAll(".dd-t[data-bt]").forEach(function (b) {
      b.onclick = function () {
        m.querySelectorAll(".dd-t[data-bt]").forEach(function (x) { x.classList.toggle("on", x === b); });
        _ddVpPatch(id, { vpBoxTransparency: +b.dataset.bt });
      };
    });
    m.querySelectorAll(".dd-w[data-vw]").forEach(function (b) {
      b.onclick = function () {
        m.querySelectorAll(".dd-w[data-vw]").forEach(function (x) { x.classList.toggle("on", x === b); });
        _ddVpPatch(id, { vpLineWidth: +b.dataset.vw });
      };
    });
    var edit = m.querySelector(".dd-edit");
    if (edit) edit.onclick = function () { m.hidden = true; _ddEditText(id); };
    m.querySelectorAll(".dd-fs").forEach(function (b) {
      b.onclick = function () {
        var c = b.dataset.c;
        _ddStyle(id, c === "transparent"
          ? { fillBackground: false, backgroundColor: "transparent" }
          : { fillBackground: true, backgroundColor: c });
        m.hidden = true;
      };
    });
    m.querySelectorAll(".dd-t[data-t]").forEach(function (b) {
      b.onclick = function () {
        _ddStyle(id, { fillBackground: true, transparency: +b.dataset.t });
        m.hidden = true;
      };
    });
    var del = m.querySelector(".dd-del");
    if (del) del.onclick = function () {
      var gid = _ddSymGroupOf(id);
      if (gid) {
        var n = _ddSymRemove(gid);
        m.hidden = true; setStatus("对称角度线已删除（" + n + " 部件）");
        return;
      }
      try { drawings.remove(id); } catch (e) {}
      m.hidden = true; setStatus("划线已删除");
    };
  }
  // 文字内容编辑（2026-10-19）：放好后立即弹、右键菜单也可再编辑。
  //   实现为图表区内的浮动输入框（不用 window.prompt：系统弹窗会打断、且不可样式化）。
  //   库的 drawing 把内容存在 **drawing.text**（见库内 pt()：e.text ? e.text : 占位符）。
  function _ddEditText(id) {
    var d = drawings;
    if (!d) return;
    var cur = null;
    try { cur = d.get(id); } catch (e) {}
    if (!cur) return;
    var host = $("klineChart");
    if (!host) return;
    var box = document.getElementById("ddTextEdit");
    if (!box) {
      box = document.createElement("div");
      box.id = "ddTextEdit"; box.className = "dd-textedit";
      box.innerHTML = '<input type="text" maxlength="60" placeholder="输入文字…">' +
                      '<button class="ok">确定</button><button class="cx">取消</button>';
      host.parentNode.appendChild(box);
    }
    var inp = box.querySelector("input");
    inp.value = cur.text || "";
    // 定位到该文字的锚点附近（coords 提供 timeToX / priceToY，非 toPixel）
    var px = null;
    try {
      var c = d.coords;
      if (c && c.timeToX && c.priceToY && cur.points && cur.points[0]) {
        var tx = c.timeToX(cur.points[0].time), ty = c.priceToY(cur.points[0].price);
        if (tx != null && ty != null) px = { x: tx, y: ty };
      }
    } catch (e) {}
    if (!px) px = { x: 120, y: 120 };
    box.style.left = (host.offsetLeft + px.x + 10) + "px";
    box.style.top = (host.offsetTop + px.y - 14) + "px";
    box.hidden = false;
    setTimeout(function () { inp.focus(); inp.select(); }, 30);

    var close = function () { box.hidden = true; };
    var commit = function () {
      var v = (inp.value || "").trim();
      var now = null;
      try { now = d.get(id); } catch (e) {}
      if (now) {
        try {
          d.update(Object.assign({}, now, { text: v || "文字" }));
        } catch (e) {}
      }
      close();
      setStatus("文字已更新");
    };
    box.querySelector(".ok").onclick = commit;
    box.querySelector(".cx").onclick = close;
    inp.onkeydown = function (e) {
      if (e.key === "Enter") { e.preventDefault(); commit(); }
      else if (e.key === "Escape") { e.preventDefault(); close(); }
      e.stopPropagation();          // 防 ESC 冒泡到浮层栈（会关掉整个 K 线弹窗）
    };
  }

  // 库 kind → 工具名（偏好按**工具**存，不按库 kind：水平线段与线段共用 trend-line）
  var DD_KIND_TOOL = {
    "trend-line": "trend-line", "fib-retracement": "pct-line", "ray": "ray",
    "rectangle": "rectangle", "text": "text", "circle": "circle", "ellipse": "ellipse"
  };
  var DD_FILL_KINDS = { rectangle: 1, circle: 1, ellipse: 1 };

  // 区间成交量样式写入（2026-11-08）：它的样式全在 style.vp 里，顶层 color/lineWidth 对它无效
  //   → 右键菜单选完先落偏好，再**整份重算** vp（颜色/透明度/线宽同源，不手拼半份）。
  function _ddVpPatch(id, patch) {
    var cur = null;
    try { cur = drawings.get(id); } catch (e) {}
    if (!cur) { setStatus("区间成交量未找到"); return; }
    var pref = _ddPref("fixed-range-volume-profile");
    Object.keys(patch).forEach(function (k) { pref[k] = patch[k]; });
    _ddSavePrefs();
    try {
      drawings.update(Object.assign({}, cur, {
        style: Object.assign({}, cur.style || {}, { vp: _ddVpStyle("fixed-range-volume-profile", cur.style || {}, cur.points) })
      }));
    } catch (e) { setStatus("区间成交量样式未更新"); return; }
    setStatus("区间成交量样式已更新（已记住）");
  }

  function _ddStyle(id, patch) {
    // 对称角度线：颜色/线宽要打到两条臂上
    var gid = (typeof _ddSymGroupOf === "function") ? _ddSymGroupOf(id) : null;
    var targets = [id];
    if (gid) {
      var g = _ddSymGroups[gid];
      if (g) targets = g.ids.slice(0, 2);
    }
    var hit = 0, tool = null, firstKind = null;
    targets.forEach(function (x) {
      var cur = null;
      try { cur = drawings.get(x); } catch (e) {}
      if (!cur) return;
      firstKind = firstKind || cur.kind;
      if (!tool) tool = cur.__ddTool || (gid ? "trend-angle" : (DD_KIND_TOOL[cur.kind] || null));
      var next = Object.assign({}, patch);
      // 矩形类（2026-10-19 主人「框的颜色设置与填充色保持一致」）：两个字段永远同值
      if (DD_FILL_KINDS[cur.kind]) {
        if (patch.color != null) next.backgroundColor = patch.color;
        if (patch.backgroundColor != null) next.color = patch.backgroundColor;
      }
      // 百分比线：颜色改了 → 所有层级跟着改（单色，不再多色）
      if (cur.kind === "fib-retracement" && patch.color != null) {
        next.levels = _ddPctLevels(patch.color);
      }
      try {
        drawings.update(Object.assign({}, cur, { style: Object.assign({}, cur.style || {}, next) }));
        hit++;
      } catch (e) {}
    });
    // ---- 持久化：把「用户改过的那一项」记进该工具的偏好，下次画同类工具直接套用 ----
    if (hit && tool) {
      var prefs = _ddPref(tool);
      Object.keys(patch).forEach(function (k) {
        if (k === "levels") return;
        if (patch.color != null && DD_FILL_KINDS[firstKind] && k === "color") {
          prefs.backgroundColor = patch.color;
        }
        prefs[k] = patch[k];
      });
      if (patch.color != null && tool === "pct-line") prefs.color = patch.color;
      _ddSavePrefs();
    }
    setStatus(hit ? "划线样式已更新（已记住）" : "划线样式未更新");
  }
  function _ddCloseMenu() {
    var m = document.getElementById("ddMenu");
    if (m) m.hidden = true;
  }
  document.addEventListener("pointerdown", function (e) {
    var m = document.getElementById("ddMenu");
    if (m && !m.hidden && !e.target.closest("#ddMenu")) _ddCloseMenu();
  }, true);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") _ddCloseMenu(); });
  // ================= 右键拖拽测距（2026-10-19 主人） =================
  // 交互（主人原话）：K 线面板上**按住右键**=起点，拖动实时画矩形，**松开右键**=终点并定稿，
  //   矩形旁显示区间数值；**已定稿后再单击右键**=取消（纯临时测量，不落盘、不进划线系统）。
  // 边界：① 仅日/周/分钟蜡烛链（分时 t 由 HQChart 渲染，坐标系不同 → 明确提示不支持）；
  //       ② 矩形垂直方向**钳在主图窗内**（拖进副图不越界，避免量价坐标混算）；
  //       ③ 位移 < RM_MIN_PX 视为「单击右键」→ 走取消，不生成 0 面积矩形。
  var _rmDown = null, _rmDrag = false, _rmCommitted = false, _rmHadBefore = false;
  var _rmLastWasDrag = false, _rmLastAt = 0;      // 右键单击/拖拽判定（下单菜单 vs 测距）
  var _rangeVp = null;                             // 右键框的三条价值线（与区间成交量同口径；锁用）
  var _rangeDebug = null;
  // 区间成交量渲染快照（2026-11-13 夏天）：最近 20 次 _rmDist/_vpLinesFor 的输入+输出，
  //   用于定位“同一区间两次渲染不一致”；window.__KLINE_VP_TRACE() 导出。
  var _vpTrace = [];
  function _vpTraceStart(kind, lo, hi, t0, t1, fast) {
    var r = { at: Date.now(), kind: kind, lo: lo, hi: hi, t0: t0, t1: t1, fast: !!fast,
      srcN: 0, srcMin: 0, pLo: null, pHi: null, bins: null, total: null, gran: null, ok: false };
    _vpTrace.push(r);
    if (_vpTrace.length > 20) _vpTrace.shift();
    return r;
  }
  var RM_MIN_PX = 4;

  // 主图窗（pane 0）上下边界（CSS px，相对 #klineChart）；拿不到 → null（不钳制）
  function _rmPaneBounds() {
    try {
      var panes = chart.panes();
      if (!panes || !panes.length) return null;
      var h0 = panes[0].getHeight ? +panes[0].getHeight() : 0;
      if (!(h0 > 0)) return null;
      return { top: 0, bottom: h0 };
    } catch (e) { return null; }
  }

  function clearRange() {
    var b = $("kRangeBox"), i = $("kRangeInfo");
    if (b) {
      b.style.display = "none";
      b.style.background = "";
      var cv = b.querySelector("canvas.krivp");
      if (cv && cv.parentNode) cv.parentNode.removeChild(cv);
    }
    if (i) { i.style.display = "none"; i.innerHTML = ""; }
    rangeA = null; rangeB = null; _rmDown = null; _rmDrag = false; _rmCommitted = false;
    _rangeVp = null;
    try { _vpLockHide(); } catch (e) {}
  }

  // ---- 右键测距卡：区间成交量分布（2026-11-12 主人：框选范围顺便看成交量） ----
  //   与「区间成交量」同源：日线周期用 1 分钟点（_vpBars，缺的日期顺手补），其它周期用当根 K 线。
  //   只在松手定稿后计算（拖动中每帧算 5 万根没必要）。
  var RM_DIST_BINS = 12;


  // 选中日期里还没 1 分钟数据的，补一次（失败按 TTL 不重试；补完会回调重算）
  function _rmEnsureMinute(days) {
    if (!(cur && cur.period === "d" && !cur.isIndex) || _vpBusy || !days.length) return;
    _vpSync();
    var now = Date.now(), miss = [], lastDay = days[days.length - 1];
    for (var i = 0; i < days.length; i++) {
      var d = days[i], rec = _vpDays[d];
      var has = !!(rec && rec.bars && rec.bars.length);
      if (has && !(d === lastDay && !rec.complete)) continue;
      if (_vpTried[d] && now - _vpTried[d] < VP_DAY_TTL_MS) continue;
      miss.push(d);
    }
    if (miss.length) _vpFetchDays(miss);
  }

  /* 区间成交量分布：只按 X 轴区间统计 K 线，价格范围取区间内真实高低（与区间成交量画图工具一致）。
     每根 K 线的量沿 low→high 均匀摊开，不再用鼠标框的上下边裁剪。 */
  function _rmDist(lo, hi, fast, vp) {
    var t0 = lcTime(toTs((lastBars[lo] || {}).t)), t1 = lcTime(toTs((lastBars[hi] || {}).t));
    var tr = _vpTraceStart("rmDist", lo, hi, t0, t1, fast);
    if (t0 == null || t1 == null) return null;
    var src = _vpBarsInRange(t0, t1, fast);
    tr.srcN = src.length; tr.srcMin = src.filter(function (q6) { return q6.m === 1; }).length;
    if (!src.length) return null;
    var dayMap = {}, days = [];
    for (var di = lo; di <= hi; di++) {
      var d8 = String((lastBars[di] || {}).t || "").replace(/\D/g, "").slice(0, 8);
      if (d8 && !dayMap[d8]) { dayMap[d8] = 1; days.push(d8); }
    }
    var useMin = !fast && !!(cur && cur.period === "d" && !cur.isIndex);
    var i, j;
    // 价格范围以区间内**有成交量的日线 K 线** low/high 为准（夏天口径，2026-11-13）：
    //   分钟源高点多低于日线高点，用分钟极值会把框画矮。
    var qLo = Infinity, qHi = -Infinity;
    for (i = lo; i <= hi; i++) {
      var db = lastBars[i];
      if (!db || !(+db.v > 0)) continue;
      if (+db.l < qLo) qLo = +db.l;
      if (+db.h > qHi) qHi = +db.h;
    }
    if (!(qHi > qLo)) {                       // 无日线范围时回退分钟源
      for (j = 0; j < src.length; j++) {
        var b0 = src[j]; if (!(+b0.volume > 0)) continue;
        var l0 = +b0.low, h0 = +b0.high; if (!(h0 >= l0)) continue;
        if (l0 < qLo) qLo = l0;
        if (h0 > qHi) qHi = h0;
      }
    }
    if (!(qHi > qLo)) return null;
    var BASE = qLo, TOP = qHi;
    var BINS = (vp && +vp.rows) || _vpStableRows([{ price: BASE }, { price: TOP }]) || RM_DIST_BINS;
    BINS = Math.max(4, Math.min(200, BINS));
    var step = (TOP - BASE) / BINS;
    var vols = [], ups = [], downs = [], total = 0;
    for (i = 0; i < BINS; i++) { vols.push(0); ups.push(0); downs.push(0); }
    for (j = 0; j < src.length; j++) {
      var b = src[j], v = +b.volume || 0;
      if (!(v > 0)) continue;
      var bl = +b.low, bh = +b.high;
      if (!(bh >= bl)) continue;
      var cl = bl, ch = bh;
      if (!(ch >= cl)) continue;
      var isUp = +b.close >= +b.open ? 1 : 0;
      var span = bh - bl;
      if (!(span > 0)) {                     // 1 分钟点：量全落在自己的价格上
        var k0 = Math.max(0, Math.min(BINS - 1, Math.floor(((bl + bh) / 2 - BASE) / step)));
        vols[k0] += v; total += v;
        if (isUp) ups[k0] += v; else downs[k0] += v;
        continue;
      }
      var k1 = Math.max(0, Math.min(BINS - 1, Math.floor((cl - BASE) / step)));
      var k2 = Math.max(0, Math.min(BINS - 1, Math.floor((ch - BASE) / step)));
      for (var k = k1; k <= k2; k++) {
        var blo = BASE + k * step, bhi = blo + step;
        var ov = Math.min(ch, bhi) - Math.max(cl, blo);
        if (ov > 0) {
          var vv = v * ov / span;
          vols[k] += vv; total += vv;
          if (isUp) ups[k] += vv; else downs[k] += vv;
        }
      }
    }
    if (!(total > 0)) return null;
    var maxV = 0, poc = 0, sumPV = 0;
    for (i = 0; i < BINS; i++) {
      if (vols[i] > maxV) { maxV = vols[i]; poc = i; }
      sumPV += vols[i] * (BASE + (i + 0.5) * step);
    }
    var cum = 0, lo90 = BASE, hi90 = TOP, gotLo = false;
    for (i = 0; i < BINS; i++) {
      cum += vols[i] / total;
      if (!gotLo && cum >= 0.05) { lo90 = BASE + i * step; gotLo = true; }
      if (cum >= 0.95) { hi90 = BASE + (i + 1) * step; break; }
    }
    // 价值区读法（2026-11-13 夏天）：细档只画柱，POC/VA 在统计档（带宽=跨度/40）上读。
    var vaPct = (vp && vp.vaVolume != null) ? Math.max(1, Math.min(100, +vp.vaVolume)) : 70;
    var rd = _vpReadStat(src, BASE, TOP, vaPct, 0.01);
    if (!rd) return null;
    var vaFrom = Math.max(0, Math.min(BINS - 1, Math.floor((rd.val - BASE) / step)));
    var vaTo = Math.max(0, Math.min(BINS - 1, Math.ceil((rd.vah - BASE) / step) - 1));
    var poc = Math.max(0, Math.min(BINS - 1, Math.floor((rd.poc - BASE) / step)));
    var minDays = 0;
    for (i = 0; i < days.length; i++) {
      var r0 = _vpDays[days[i]];
      if (r0 && r0.bars && r0.bars.length) minDays++;
    }
    var gran = fast ? "K线" : (!useMin ? (cur && cur.period === "d" ? "日线" : "本周期")
      : (minDays >= days.length ? "1分钟" : (minDays ? "1分钟+日线" : "日线")));
    if (useMin) _rmEnsureMinute(days);   // 先用现有数据画，补完会回调重算
    tr.pLo = BASE; tr.pHi = TOP; tr.bins = BINS; tr.total = total; tr.gran = gran; tr.ok = true;
    return {
      bins: BINS, step: step, vols: vols, up: ups, down: downs, total: total, maxV: maxV, poc: poc,
      pocPrice: rd.poc, vahPrice: rd.vah, valPrice: rd.val,
      mean: sumPV / total, pLo: BASE, pHi: TOP, lo90: lo90, hi90: hi90, vaFrom: vaFrom, vaTo: vaTo,
      vaCum: rd.vaCum, vaTarget: rd.vaTarget, statRows: rd.rows, statStep: rd.step, gran: gran,
      days: days, srcN: src.length, srcMin: src.filter(function (q5) { return q5.m === 1; }).length
    };
  }

  // 把成交量柱画进测距框（设置全部走区间成交量的 vp：颜色/透明度/线宽/线可见性/分档/价值区比例/柱宽/左右）
  function _rmDrawVp(d, W, H, vp) {
    var box = $("kRangeBox");
    if (!box) return;
    var cv = box.querySelector("canvas.krivp");
    if (!cv) {
      cv = document.createElement("canvas");
      cv.className = "krivp";
      box.appendChild(cv);
    }
    var ctx = cv.getContext("2d");
    if (!ctx) return;
    if (!d || !(d.maxV > 0) || !(H > 0)) {   // 拖动中/无数据：只清空，不重设画布尺寸
      if (cv.width && cv.height) ctx.clearRect(0, 0, cv.width, cv.height);
      return;
    }
    var dpr = window.devicePixelRatio || 1;
    cv.width = Math.max(1, Math.round(W * dpr));
    cv.height = Math.max(1, Math.round(H * dpr));
    cv.style.width = W + "px"; cv.style.height = H + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    var bins = d.bins, barH = H / bins;
    var pctW = (vp && +vp.percentWidth) ? Math.max(5, Math.min(100, +vp.percentWidth)) : 30;
    var MAXW = W * pctW / 100;
    var upC = (vp && vp.upColor) || "rgba(255,91,91,0.55)";
    var dnC = (vp && vp.downColor) || "rgba(53,201,127,0.55)";
    var right = !!(vp && vp.placement === "right");
    for (var i = 0; i < bins; i++) {
      var y = H - (i + 1) * barH;
      var uw = d.up[i] / d.maxV * MAXW, dw = d.down[i] / d.maxV * MAXW;
      var bh = Math.max(1, barH - 0.8);
      var inVA = (i >= d.vaFrom && i <= d.vaTo);
      var cU = (inVA && vp && vp.vaUpColor) ? vp.vaUpColor : upC;
      var cD = (inVA && vp && vp.vaDownColor) ? vp.vaDownColor : dnC;
      if (!right) {
        if (uw > 0.3) { ctx.fillStyle = cU; ctx.fillRect(0, y + 0.4, uw, bh); }
        if (dw > 0.3) { ctx.fillStyle = cD; ctx.fillRect(uw, y + 0.4, dw, bh); }
      } else {
        if (uw > 0.3) { ctx.fillStyle = cU; ctx.fillRect(W - uw, y + 0.4, uw, bh); }
        if (dw > 0.3) { ctx.fillStyle = cD; ctx.fillRect(W - uw - dw, y + 0.4, dw, bh); }
      }
    }
    // 三条价值区线：价格取统计档读数；可见性/颜色/线宽/虚实仍取区间成交量设置
    var priceY = function (p) { return H - ((+p - d.pLo) / (d.pHi - d.pLo)) * H; };
    var yPoc = priceY(d.pocPrice);
    var yVah = priceY(d.vahPrice);
    var yVal = priceY(d.valPrice);
    var drawLine = function (cfg, y) {
      if (!cfg || cfg.visible === false) return;
      ctx.lineWidth = Math.max(1, Math.min(4, +cfg.width || 1));
      ctx.strokeStyle = cfg.color || "rgba(232,232,232,0.75)";
      ctx.setLineDash(cfg.style === "dashed" ? [4, 3] : []);
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    };
    drawLine(vp && vp.vah, yVah);
    drawLine(vp && vp.poc, yPoc);
    drawLine(vp && vp.val, yVal);
    // 三条线标注（2026-11-12：主人核对 POC 位置；柱体在左 30%，右侧留白够写）
    var label = function (cfg, y, name, price) {
      if (!cfg || cfg.visible === false) return;
      ctx.save();
      ctx.font = "10px system-ui, -apple-system, 'Segoe UI', sans-serif";
      ctx.textAlign = "right"; ctx.textBaseline = "bottom";
      ctx.fillStyle = cfg.color || "rgba(232,232,232,0.85)";
      var ty = Math.max(11, Math.min(H - 2, y - 2));
      ctx.fillText(name + " " + (+price).toFixed(2), W - 4, ty);
      ctx.restore();
    };
    label(vp && vp.vah, yVah, "VAH", d.vahPrice);
    label(vp && vp.poc, yPoc, "POC", d.pocPrice);
    label(vp && vp.val, yVal, "VAL", d.valPrice);
    // 调试/核对用：三条线的价格（不显示在界面）
    cv.dataset.vah = (+d.vahPrice).toFixed(2);
    cv.dataset.val = (+d.valPrice).toFixed(2);
    cv.dataset.poc = (+d.pocPrice).toFixed(2);
  }

  // 分钟数据补完后（_vpFetchDays 回调）重画框内成交量
  _vpAfterChange = function () {
    _vpLineEpoch++; _vpLineCache = {};
    if (_rmCommitted && rangeA && rangeB) { try { renderRange(); } catch (e) {} }
  };

  function renderRange() {
    var box = $("kRangeBox"), info = $("kRangeInfo"), wrap = $("klineChart");
    if (!box || !info || !wrap || !rangeA || !rangeB) return;
    var ts = chart.timeScale();
    var i1 = _barIndexAtX(rangeA.x, ts, lastBars.length), i2 = _barIndexAtX(rangeB.x, ts, lastBars.length);
    if (i1 == null || i2 == null || !lastBars.length) { info.style.display = "none"; return; }
    var lo = Math.max(0, Math.min(i1, i2)), hi = Math.min(lastBars.length - 1, Math.max(i1, i2));
    var n = hi - lo + 1;
    _rangeVp = null;

    // 区间成交量为主（2026-11-12 主人纠偏）：**只按 X 轴区间统计 K 线**，价格范围取区间内真实高低，
    //   不再用鼠标框的上下边裁剪；框的上下边跟着成交量的价格范围走（与区间成交量画图工具一致）。
    var dd = null, vp = null;
    try { dd = _rmDist(lo, hi, !_rmCommitted); } catch (e) { dd = null; }
    try {
      // 设置与「区间成交量」共用一份：颜色/透明度/分档/价值区比例/柱宽/左右
      vp = _ddVpStyle("fixed-range-volume-profile", {}, [{ price: dd ? dd.pLo : 0 }, { price: dd ? dd.pHi : 1 }]);
      if (dd && vp && +vp.rows && +vp.rows !== dd.bins) dd = _rmDist(lo, hi, !_rmCommitted, vp);
    } catch (e) { vp = null; }
    _rangeDebug = dd ? {
      lo: lo, hi: hi, dateLo: (lastBars[lo] || {}).t, dateHi: (lastBars[hi] || {}).t,
      days: dd.days || [], pLo: dd.pLo, pHi: dd.pHi, bins: dd.bins, total: dd.total,
      srcN: dd.srcN, srcMin: dd.srcMin, vaFrom: dd.vaFrom, vaTo: dd.vaTo,
      volsPct: (dd.vols || []).map(function (v, i) { return { i: i, pct: dd.total > 0 ? +(v / dd.total * 100).toFixed(3) : 0 }; })
    } : null;
    var yA = rangeA.y, yB = rangeB.y;
    var pLo = null, pHi = null;
    if (dd && dd.pHi > dd.pLo) {
      pLo = dd.pLo; pHi = dd.pHi;
      var yhi = sCandle.priceToCoordinate(pHi), ylo = sCandle.priceToCoordinate(pLo);
      if (yhi != null && ylo != null) { yA = yhi; yB = ylo; }
    } else {
      // 无成交量数据（如框内无成交）→ 回退到鼠标框的上下边，只显示详情
      var pA = sCandle.coordinateToPrice(yA), pB = sCandle.coordinateToPrice(yB);
      pHi = (pA != null && pB != null) ? Math.max(pA, pB) : null;
      pLo = (pA != null && pB != null) ? Math.min(pA, pB) : null;
    }
    // 垂直钳制在主图窗内（拖进副图/坐标轴时不让矩形跑出价格区）
    var pb = _rmPaneBounds();
    if (pb) {
      yA = Math.max(pb.top, Math.min(pb.bottom, yA));
      yB = Math.max(pb.top, Math.min(pb.bottom, yB));
    }
    // 坐标基准换算（2026-10-19 修「起点固定鼠标上方、不跟随」）：
    //   pointer 坐标是相对 #klineChart 的，而 #kRangeBox / #kRangeInfo 是 .kbox 的绝对定位子元素
    //   → 必须加上图表自身的 offsetLeft/offsetTop（图表上方还有一行工具栏）。
    //   同口径见 drawChips / renderLegend / kTip 定位（它们都加了 offset）。
    var baseL = wrap.offsetLeft, baseT = wrap.offsetTop;
    var L = Math.min(rangeA.x, rangeB.x), W = Math.abs(rangeA.x - rangeB.x);
    var T = Math.min(yA, yB), H = Math.abs(yA - yB);
    // 右键框的三条价值线（与 canvas 同口径）→ 锁图标用；松手定稿后才参与
    if (_rmCommitted && dd && dd.pHi > dd.pLo) {
      var rt0 = lcTime(toTs((lastBars[lo] || {}).t)), rt1 = lcTime(toTs((lastBars[hi] || {}).t));
      if (rt0 != null && rt1 != null) {
        _rangeVp = {
          left: L, right: L + W, top: T, bottom: T + H,
          t0: rt0, t1: rt1,
          pLo: dd.pLo, pHi: dd.pHi,
          poc: dd.pocPrice,
          vah: dd.vahPrice,
          val: dd.valPrice,
          vaCum: dd.vaCum, vaTarget: dd.vaTarget,
          showPoc: !(vp && vp.poc && vp.poc.visible === false),
          showVah: !(vp && vp.vah && vp.vah.visible === false),
          showVal: !(vp && vp.val && vp.val.visible === false)
        };
      }
    }
    box.style.display = "block";
    box.style.background = (vp && vp.boxColor) ? vp.boxColor : "";
    box.style.left = (baseL + L) + "px"; box.style.top = (baseT + T) + "px";
    box.style.width = W + "px"; box.style.height = H + "px";
    // 面积太小（几乎原地）→ 不弹数值（拖动中会频繁触发）
    if (H < 2 && W < 2) { info.style.display = "none"; return; }

    // 区间统计（成交量/额/换手用区间内真实数据）
    // 2026-10-19 主人：「振幅不太对，干脆去掉，改成阴线与阳线的数量对比」。
    //   口径：逐根比 收 vs 开 —— 收>开=阳（红）、收<开=阴（绿）、收=开=平（不计入红绿）。
    //   不做任何跨根累积/复合，就是数根数。
    var vSum = 0, aSum = 0, toSum = 0, toOk = false, aOk = false;
    var nUp = 0, nDown = 0, nFlat = 0;
    for (var i = lo; i <= hi; i++) {
      var bb = lastBars[i]; if (!bb) continue;
      vSum += (+bb.v || 0);
      if (bb.amount != null && !isNaN(+bb.amount)) { aSum += +bb.amount; aOk = true; }
      if (bb.turnover != null && !isNaN(+bb.turnover)) { toSum += +bb.turnover; toOk = true; }
      var bo = +bb.o, bc = +bb.c;
      if (bo > 0 && bc > 0) {
        if (bc > bo) nUp++;
        else if (bc < bo) nDown++;
        else nFlat++;
      }
    }
    var c0 = +((lastBars[lo] || {}).c), c1 = +((lastBars[hi] || {}).c);
    var chg = (c0 > 0 && c1 > 0) ? (c1 / c0 - 1) * 100 : null;

    var f2 = function (v) { return (v == null || !isFinite(+v)) ? "—" : (+v).toFixed(2); };
    var fpc = function (v) { return (v == null || !isFinite(+v)) ? "—" : ((+v > 0 ? "+" : "") + (+v).toFixed(2) + "%"); };
    var cls = function (v) { return (v == null || !isFinite(+v)) ? "" : (+v > 0 ? "up" : (+v < 0 ? "down" : "")); };
    // 量：源 v 单位=股 → 折算手（1 手 = 100 股），与盘口/成交口径一致
    var fVol = function (shares) {
      var lots = (shares || 0) / 100;
      if (lots >= 1e4) return (lots / 1e4).toFixed(2) + " 万手";
      return Math.round(lots) + " 手";
    };
    var fAmt = function (yuan) {
      if (!(yuan > 0)) return "—";
      if (yuan >= 1e8) return (yuan / 1e8).toFixed(2) + " 亿";
      if (yuan >= 1e4) return (yuan / 1e4).toFixed(1) + " 万";
      return Math.round(yuan) + " 元";
    };

    var row = function (k, v, c) {
      return '<div class="kri-k">' + esc(k) + '</div><div class="kri-v ' + (c || "") + '">' + v + "</div>";
    };
    var prec = dd ? (dd.gran === "1分钟" ? "1分钟（近10天真实高低 / 历史段收盘价路径）"
      : dd.gran === "1分钟+日线" ? "1分钟+日线回退（精度混合）"
      : dd.gran === "日线" ? "日线（无分钟数据）" : dd.gran) : "—";
    info.innerHTML =
      '<div class="kri-grid">' +
        row("价格区间", f2(pLo) + " ~ " + f2(pHi)) +
        row("区间涨跌", fpc(chg), cls(chg)) +
        row("K 线根数", n + " 根") +
        row("阳 / 阴", '<span class="kri-up">' + nUp + "</span>"
          + '<span class="kri-slash"> / </span>'
          + '<span class="kri-dn">' + nDown + "</span>"
          + (nFlat ? '<span class="kri-flat">（平 ' + nFlat + '）</span>' : "")) +
        row("成交量", fVol(vSum)) +
        row("成交额", aOk ? fAmt(aSum) : "—") +
        (toOk ? row("区间换手", toSum.toFixed(2) + "%") : "") +
      "</div>";
    info.style.display = "block";
    info.style.width = "auto";
    // 精度说明不能把卡片撑宽：先按原有数据行定宽，再加可换行的小字，宽度不超过表格本身
    var _grid = info.querySelector(".kri-grid");
    var _gw = _grid ? _grid.offsetWidth : 0;
    var _foot = document.createElement("div");
    _foot.className = "kri-foot";
    if (_gw > 0) _foot.style.maxWidth = _gw + "px";
    _foot.textContent = "数据精度：" + prec + " · 任意操作可清除";
    info.appendChild(_foot);
    // 跟随矩形：优先放右侧，超出则放左侧；垂直方向不越出主图窗。
    //   右边界要扣掉右侧价格轴宽度（否则卡片会压在价格刻度上，挡读数）。
    var axisW = 0;
    try {
      var ps = chart.priceScale("right");
      if (ps && typeof ps.width === "function") axisW = +ps.width() || 0;
    } catch (e) {}
    var rightLimit = wrap.clientWidth - axisW - 6;
    var IL = L + W + 8, IT = T;
    if (IL + info.offsetWidth > rightLimit) IL = Math.max(6, L - info.offsetWidth - 8);
    if (IL + info.offsetWidth > rightLimit) IL = Math.max(6, rightLimit - info.offsetWidth);
    var maxT = (pb ? pb.bottom : wrap.clientHeight) - info.offsetHeight - 6;
    if (IT > maxT) IT = Math.max(6, maxT);
    if (IT < 6) IT = 6;
    info.style.left = (baseL + IL) + "px"; info.style.top = (baseT + IT) + "px";
    // 成交量柱：直接画进框里（已在上方按 X 轴区间算好；拖动中近似，松手后 1 分钟）
    _rmDrawVp(dd, W, H, vp);
  }

  // ---- 价值区线悬停「锁」→ 生成向右射线（2026-11-12 主人）----
  //   不新增口径：射线就是划线工具里的 ray，样式/持久化全走它。
  var _vpLockCtx = null, _vpLockTimer = 0;
  function _vpLockHide() {
    if (_vpLockTimer) { clearTimeout(_vpLockTimer); _vpLockTimer = 0; }
    var b = $("kVpLock");
    if (b) b.style.display = "none";
    _vpLockCtx = null;
  }
  function bindVpLock() {
    var wrap = $("klineChart"), btn = $("kVpLock");
    if (!wrap || !btn || wrap.__vpLockBound) return;
    wrap.__vpLockBound = true;
    var hideSoon = function (ms) {
      clearTimeout(_vpLockTimer);
      _vpLockTimer = setTimeout(_vpLockHide, ms == null ? 220 : ms);
    };
    btn.addEventListener("pointerenter", function () { clearTimeout(_vpLockTimer); });
    btn.addEventListener("pointerleave", function () { hideSoon(500); });
    btn.addEventListener("pointerdown", function (e) { e.preventDefault(); e.stopPropagation(); }, true);
    btn.addEventListener("click", function (e) {
      e.preventDefault(); e.stopPropagation();
      var c = _vpLockCtx;
      if (!c) return;
      var p = +c.price, t0 = +c.t0, t1 = +c.t1;
      if (!(p > 0) || !(t1 > t0)) { _vpLockHide(); return; }
      var obj = _ddBuild("ray", [{ time: t0, price: p }, { time: t1, price: p }]);
      if (!obj) { setStatus("射线创建失败"); return; }
      try { drawings.add(obj); } catch (err) { setStatus("射线创建失败"); return; }
      _ddRedraw();
      setStatus("已锁定为向右射线 · " + p.toFixed(2));
      _vpLockHide();
    });
    wrap.addEventListener("pointermove", function (e) {
      if (e.buttons || !drawings || !sCandle || !cur || cur.period === "t") { hideSoon(0); return; }
      var r = wrap.getBoundingClientRect();
      var x = e.clientX - r.left, y = e.clientY - r.top;
      var ts = chart.timeScale();
      var list = [];
      try { list = drawings.drawings() || []; } catch (err) { return; }
      var best = null;
      for (var i = 0; i < list.length; i++) {
        var d = list[i];
        if (!d || d.kind !== "fixed-range-volume-profile" || !d.points || d.points.length < 2) continue;
        var ln = _vpLinesFor(d);
        if (!ln) continue;
        var xa = ts.timeToCoordinate(d.points[0].time), xb = ts.timeToCoordinate(d.points[1].time);
        if (xa == null || xb == null) continue;
        var left = Math.min(xa, xb) - 8, right = Math.max(xa, xb) + 30;
        if (x < left || x > right) continue;
        var cands = [["poc", ln.poc], ["vah", ln.vah], ["val", ln.val]];
        for (var k = 0; k < cands.length; k++) {
          var py = sCandle.priceToCoordinate(cands[k][1]);
          if (py == null) continue;
          var dy = Math.abs(py - y);
          if (dy <= 5 && (!best || dy < best.dy)) {
            best = {
              price: cands[k][1], y: py, dy: dy, x: Math.max(xa, xb),
              t0: Math.min(+d.points[0].time, +d.points[1].time), t1: Math.max(+d.points[0].time, +d.points[1].time)
            };
          }
        }
      }
      if (_rangeVp && _rmCommitted) {
        var rv = _rangeVp;
        if (x >= rv.left - 8 && x <= rv.right + 30 && y >= rv.top - 6 && y <= rv.bottom + 6) {
          var rl = [];
          if (rv.showPoc) rl.push(rv.poc);
          if (rv.showVah) rl.push(rv.vah);
          if (rv.showVal) rl.push(rv.val);
          for (var q = 0; q < rl.length; q++) {
            var py2 = sCandle.priceToCoordinate(rl[q]);
            if (py2 == null) continue;
            var dy2 = Math.abs(py2 - y);
            if (dy2 <= 5 && (!best || dy2 < best.dy)) {
              best = { price: rl[q], y: py2, dy: dy2, x: rv.right - 26, t0: rv.t0, t1: rv.t1 };
            }
          }
        }
      }
      if (!best) { hideSoon(700); return; }
      clearTimeout(_vpLockTimer); _vpLockTimer = 0;
      var bx = best.x + 8;
      if (bx + 22 > wrap.clientWidth) bx = Math.max(4, best.x - 26);
      btn.style.left = (wrap.offsetLeft + bx) + "px";
      btn.style.top = (wrap.offsetTop + best.y - 10) + "px";
      btn.style.display = "flex";
      _vpLockCtx = { price: best.price, t0: best.t0, t1: best.t1 };
    });
    wrap.addEventListener("pointerleave", function () { hideSoon(1500); });
  }

  function bindRange() {
    var wrap = $("klineChart");
    if (!wrap || wrap.__rangeBound) return;
    wrap.__rangeBound = true;
    // 图表区右键：拖拽=测距（既有）；**单击（未拖动）=下单菜单**（2026-10-21 主人）
    wrap.addEventListener("contextmenu", function (e) {
      e.preventDefault(); e.stopPropagation();
      var clicked = !_rmLastWasDrag && (Date.now() - (_rmLastAt || 0) < 800);
      if (clicked && window.KOrder && typeof KOrder.chartContextCandle === "function") {
        KOrder.chartContextCandle(e);
      }
    });
    wrap.addEventListener("pointerdown", function (e) {
      if (e.button !== 2) return;                        // 只认右键
      if (cur.period === "t") { setStatus("测距不支持分时（请切日/周/分钟档）"); return; }
      if (!lastBars.length || !chart) return;
      e.preventDefault();
      var r = wrap.getBoundingClientRect();
      var x = e.clientX - r.left, y = e.clientY - r.top;
      _rmHadBefore = _rmCommitted;          // 记下「按下前是否已有定稿」→ 单击右键据此决定是否提示
      hideTip();                            // 按下即藏 K 线 tooltip（否则旧浮层会一直留在图上）
      _rmDown = { x: x, y: y }; _rmDrag = false;
      rangeA = { x: x, y: y }; rangeB = { x: x, y: y }; _rmCommitted = false;
      try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
    });
    wrap.addEventListener("pointermove", function (e) {
      if (!_rmDown) return;
      var r = wrap.getBoundingClientRect();
      var x = e.clientX - r.left, y = e.clientY - r.top;
      if (!_rmDrag && (Math.abs(x - _rmDown.x) + Math.abs(y - _rmDown.y)) >= RM_MIN_PX) _rmDrag = true;
      if (!_rmDrag) return;
      rangeB = { x: x, y: y };
      renderRange();
    });
    var _finish = function (e) {
      if (!_rmDown) return;
      var wasDrag = _rmDrag;
      var r = wrap.getBoundingClientRect();
      var x = e.clientX - r.left, y = e.clientY - r.top;
      _rmDown = null; _rmDrag = false;
      _rmLastWasDrag = wasDrag;          // 2026-10-21 下单模块：区分「右键单击=下单菜单」与「右键拖拽=测距」
      _rmLastAt = Date.now();
      try { wrap.releasePointerCapture(e.pointerId); } catch (err) {}
      if (!wasDrag) {                                   // 单击右键 = 取消已定稿的测量
        var had = _rmHadBefore;
        clearRange();
        _rmHadBefore = false;
        if (had) setStatus("测量已清除");
        return;
      }
      rangeB = { x: x, y: y };
      _rmCommitted = true;
      renderRange();
      setStatus("测量：任意操作可清除");
    };
    wrap.addEventListener("pointerup", _finish);
    wrap.addEventListener("pointercancel", function () { _rmDown = null; _rmDrag = false; });
    // 2026-10-19（主人：清除逻辑从右键改为任意操作都可以清除）：
    //   定稿后的测量是临时读数 —— 只要用户**再做任何操作**（左键按下 / 滚轮缩放 / 按键 /
    //   切周期换票），立即清除。捕获阶段绑在 document 上，避免被子元素 stopPropagation 吞掉。
    //   排除项：右键按下（那是开始新一次测量，自己会复位）、以及正在拖动的过程。
    var _rmAnyClear = function () {
      if (!_rmCommitted || _rmDown) return;
      clearRange();
      setStatus("测量已清除");
    };
    document.addEventListener("pointerdown", function (e) {
      if (e.button === 2) return;              // 右键 = 开始新测量，不在此清除
      // 点击价值区「锁」要保持测距框（否则点击前框就被清了，射线生成失败）
      // 2026-11-13 晚（主人报「点设置卡片会不会穿到下层」）：弹窗内的面板/浮层不算「点图」，不清测距
      if (e.target && e.target.closest && e.target.closest("#kVpLock,#kIndPanel,#kToolPanel,#kMinPanel,#kBgPanel,#kF10Panel,#kQuotePanel,#kListPanel")) return;
      _rmAnyClear();
    }, true);
    document.addEventListener("wheel", function (e) {
      if (e.target && e.target.closest && e.target.closest("#kIndPanel,#kToolPanel,#kMinPanel,#kBgPanel,#kF10Panel,#kQuotePanel,#kListPanel")) return;
      _rmAnyClear();
    }, { capture: true, passive: true });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" || e.key === "Shift" || e.key === "Control" || e.key === "Alt") return;
      _rmAnyClear();
    }, true);
    // 分时区（#hq_minute，HQChart 承载）不参与测距（坐标系不同）——但右键仍要拦下原生菜单，
    //   否则同一张弹窗里右键行为分裂（图上测距 / 分时区弹浏览器菜单）。
    var hq = $("hq_minute");
    if (hq && !hq.__rangeCtxBound) {
      hq.__rangeCtxBound = true;
      // 2026-10-21 修（主人报：分时右键打不开）：HQChart 在 canvas 上会 stopPropagation，
      //   冒泡阶段收不到 → 改捕获阶段，在 canvas 之前拦下。
      hq.addEventListener("contextmenu", function (e) {
        e.preventDefault(); e.stopPropagation();
        if (cur.period === "t") {
          // 2026-10-21 分时右键改为下单入口（测距本就只支持蜡烛链）。
          if (window.KOrder && typeof KOrder.chartContext === "function") { KOrder.chartContext(e); return; }
          setStatus("测距不支持分时（请切日/周/分钟档）");
        }
      }, true);
    }
  }

  // ================= 面板交互绑定 =================
  // ================= 成本线拖拽 → 止损条件单（2026-10-21 主人） =================
  // 交互：在**日线**图上按住成本线（黄色虚线）上下拖 → 松手按落点价格开「条件单·止损卖出」。
  // 边界：只认左键；命中阈 ±6px；拖动不足 3px 视为误触不弹；无持仓/现价不支持时给出提示。
  // 2026-10-21 主人：图上附加线（成本 / 委托 / 条件单），LC 用 priceLine，分时用 DOM 覆盖层
  var _extraLc = [], _extraWrap = null, _extraKeys = [];
  // 2026-11-12 主人：预警线默认不画横线，只在右侧价格标尺上留一个小标记；点标记才展开那条线。
  var _alertOpen = {};          // dp_id → true（点开过的；跨重绘保留）
  var _alertLines = {};         // dp_id → priceLine（LC 路径）
  var _lastExtraList = [];      // 分时路径重绘用
  function _isAlertItem(it) { return !!(it && it.kind === "alert" && it.dp_id); }
  function alertLineOpen(dp) { return !!_alertOpen[dp]; }
  function toggleAlertLine(dp) {
    if (!dp) return;
    _alertOpen[dp] = !_alertOpen[dp];
    var ln = _alertLines[dp];
    if (ln) { try { ln.applyOptions({ lineVisible: !!_alertOpen[dp] }); } catch (e) {} }
    scheduleOwnLabels();
    if (cur.period === "t") hqSetExtraLines(_lastExtraList);
  }
  function setExtraLines(list) {
    var arr = (list || []).filter(function (x) { return x && isFinite(Number(x.price)) && Number(x.price) > 0; }).slice(0, 12);
    _lastExtraList = arr;
    if (cur.period === "t") { hqSetExtraLines(arr); return; }
    clearExtraLines();
    if (!sCandle) return;
    arr.forEach(function (it) {
      try {
        var key = _isAlertItem(it) ? ("alert:" + it.dp_id) : String(Number(it.price).toFixed(2));
        if (_isAlertItem(it)) {
          var dp = String(it.dp_id);
          var ln = putPriceLine(sCandle, {
            key: key, alert: dp,
            price: Number(it.price), color: it.color || "#ff7a45", lineWidth: 1,
            lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true,
            lineVisible: alertLineOpen(dp),   // 默认不画线，只留价标上的小标记
            title: Number(it.price).toFixed(2)     // 只留数字
          });
          _alertLines[dp] = ln;
          _extraLc.push(ln);
        } else {
          _extraLc.push(putPriceLine(sCandle, {
            price: Number(it.price), color: it.color || "#9aa4b2", lineWidth: 1,
            lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true,
            title: Number(it.price).toFixed(2)     // 只留数字
          }));
        }
        _extraKeys.push(key);
      } catch (e) {}
    });
  }
  function clearExtraLines() {
    for (var i = 0; i < _extraLc.length; i++) { try { sCandle.removePriceLine(_extraLc[i]); } catch (e) {} }
    _extraLc = [];
    // 自绘价标同步清（否则删掉的预警会在价标上留一个幽灵数字）
    for (var k = 0; k < _extraKeys.length; k++) { delete _ownLabels[_extraKeys[k]]; delete _priceLineIndex[_extraKeys[k]]; }
    _extraKeys = [];
    _alertLines = {};
    if (_extraWrap && _extraWrap.parentNode) _extraWrap.parentNode.removeChild(_extraWrap);
    _extraWrap = null;
    scheduleOwnLabels();
  }
  function hqSetExtraLines(arr) {
    var el = $("hq_minute");
    if (!el) return;
    if (_extraWrap && _extraWrap.parentNode && _extraWrap.parentNode !== el) { _extraWrap = null; }
    if (!_extraWrap) {
      if (getComputedStyle(el).position === "static") el.style.position = "relative";
      _extraWrap = document.createElement("div");
      _extraWrap.id = "hqExtraLines";
      _extraWrap.style.cssText = "position:absolute;inset:0;pointer-events:none;z-index:8;";
      el.appendChild(_extraWrap);
    }
    _extraWrap.innerHTML = "";
    arr.forEach(function (it) {
      var y = hqYAtPrice(Number(it.price));
      if (y == null) return;
      var isAlert = _isAlertItem(it);
      var open = isAlert ? alertLineOpen(String(it.dp_id)) : true;
      var row = document.createElement("div");
      row.style.cssText = "position:absolute;left:0;right:0;height:0;border-top:1px dashed " + (it.color || "#9aa4b2") + ";";
      row.style.top = Math.round(y) + "px";
      if (!open) row.style.display = "none";   // 2026-11-12：预警默认只留标签，点标签才展开线
      var lab = document.createElement("span");
      lab.style.cssText = "position:absolute;right:6px;top:-15px;font-size:10.5px;color:" + (it.color || "#9aa4b2") + ";background:rgba(0,0,0,.25);padding:0 4px;border-radius:3px;white-space:nowrap;";
      lab.textContent = Number(it.price).toFixed(2);   // 只留数字
      if (isAlert) {
        lab.style.pointerEvents = "auto";
        lab.style.cursor = "pointer";
        lab.title = open ? "点一下收起这条预警线" : "点一下展开这条预警线";
        if (open) lab.style.background = "rgba(255,122,69,.3)";
        lab.onclick = (function (dp) {
          return function (ev) { ev.stopPropagation(); toggleAlertLine(dp); };
        })(String(it.dp_id));
      }
      row.appendChild(lab);
      _extraWrap.appendChild(row);
    });
  }

  // ================= 叠加对比（2026-10-21 主人）：按涨幅%对齐画在分时上 =================

  var _costDrag = null, _costOverlay = null, _condPrev = null, _orderPrev = null, _hqOrderPrev = null;

  // 2026-10-21 主人：下单价格预览线（买入红 / 卖出绿），跟随输入框里的价格
  function setOrderPreview(price, side) {
    var p = Number(price);
    if (!isFinite(p) || p <= 0) return;
    if (cur.period === "t") { hqSetOrderPreview(p, side); return; }
    if (!sCandle) return;
    var col = side === "sell" ? "#35c97f" : "#ff5b5b";
    var title = p.toFixed(2);   // 只留数字
    try {
      if (!_orderPrev) {
        _orderPrev = sCandle.createPriceLine({ price: p, color: col, lineWidth: 1,
          lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true, title: title });
      } else {
        _orderPrev.applyOptions({ price: p, color: col, title: title });
      }
    } catch (e) { _orderPrev = null; }
  }
  function clearOrderPreview() {
    if (_hqOrderPrev && _hqOrderPrev.style) _hqOrderPrev.style.display = "none";
    if (_orderPrev && sCandle) { try { sCandle.removePriceLine(_orderPrev); } catch (e) {} }
    _orderPrev = null;
  }

  // 分时（HQChart）：价格 → 容器内 CSS y；用图内真实高低价两点标定，与 hqPriceAtY 同一套算法
  function hqYAtPrice(price) {
    var el = $("hq_minute");
    if (!el || !hqChart || !hqChart.JSChartContainer) return null;
    var c = hqChart.JSChartContainer;
    var sf = (c.Frame && c.Frame.SubFrame) ? c.Frame.SubFrame[0] : null;
    var F = sf && sf.Frame;
    if (!F || typeof F.GetYFromData !== "function") return null;
    var hi = -1e18, lo = 1e18;
    try {
      var sd = c.SourceData && c.SourceData.Data;
      if (sd && sd.length) {
        for (var i = 0; i < sd.length; i++) {
          var v = Number(sd[i].Close);
          if (isFinite(v) && v > 0) { if (v > hi) hi = v; if (v < lo) lo = v; }
        }
      }
    } catch (e) {}
    if (!(hi > lo)) return null;
    var yHi = F.GetYFromData(hi), yLo = F.GetYFromData(lo);
    if (yHi == null || yLo == null || !isFinite(yHi) || !isFinite(yLo)) return null;
    if (Math.abs(yLo - yHi) < 1e-6) return null;
    var yDev = yHi + (Number(price) - hi) * (yLo - yHi) / (lo - hi);
    var dpr = window.devicePixelRatio || 1;
    // 超出主图价格区（含底部指标窗）→ 返回 null，不画误导性的线
    try {
      var bt = (F.ChartBorder && F.ChartBorder.GetTop) ? F.ChartBorder.GetTop() : null;
      var bb = (F.ChartBorder && F.ChartBorder.GetBottom) ? F.ChartBorder.GetBottom() : null;
      if (bt != null && bb != null && (yDev < bt - 1 || yDev > bb + 1)) return null;
    } catch (e2) {}
    return yDev / dpr;
  }
  function hqSetOrderPreview(price, side) {
    var el = $("hq_minute");
    if (!el) return;
    var y = hqYAtPrice(price);
    if (y == null) {
      // 价格不在主图区间（太低/太高）→ 隐藏预览线，避免落在副图上误导
      if (_hqOrderPrev) _hqOrderPrev.style.display = "none";
      return;
    }
    if (!_hqOrderPrev || !_hqOrderPrev.parentNode) {
      if (getComputedStyle(el).position === "static") el.style.position = "relative";
      _hqOrderPrev = document.createElement("div");
      _hqOrderPrev.id = "hqOrderPrev";
      _hqOrderPrev.style.cssText = "position:absolute;left:0;right:0;height:0;pointer-events:none;z-index:9;border-top:1px dashed;";
      var lab = document.createElement("span");
      lab.style.cssText = "position:absolute;right:6px;top:-16px;padding:0 5px;border-radius:4px;font-size:11px;color:#fff;white-space:nowrap;";
      _hqOrderPrev.appendChild(lab);
      el.appendChild(_hqOrderPrev);
    }
    var col = side === "sell" ? "#35c97f" : "#ff5b5b";
    _hqOrderPrev.style.borderTopColor = col;
    _hqOrderPrev.style.top = Math.round(y) + "px";
    _hqOrderPrev.style.display = "block";
    var s = _hqOrderPrev.firstChild;
    if (s) {
      s.style.background = col;
      s.style.top = y < 20 ? "2px" : "-16px";
      s.textContent = Number(price).toFixed(2);   // 只留数字
    }
  }

  // 条件单触发价预览线（2026-10-21 主人）：灰色虚线，随面板里触发价改动实时移动
  function setCondPreview(price) {
    if (!sCandle || price == null || !isFinite(Number(price))) return;
    var p = Number(price);
    try {
      if (!_condPrev) {
        _condPrev = sCandle.createPriceLine({
          price: p,
          color: (pal && pal.dim) || "#8a94a6",
          lineWidth: 1,
          lineStyle: LC.LineStyle.Dashed,
          axisLabelVisible: true,
          title: p.toFixed(2)      // 2026-10-21 主人：标签只留数字（不写“止损/止盈”）
        });
      } else {
        _condPrev.applyOptions({ price: p });
      }
    } catch (e) { _condPrev = null; }
  }
  function clearCondPreview() {
    if (_condPrev && sCandle) { try { sCandle.removePriceLine(_condPrev); } catch (e) {} }
    _condPrev = null;
  }

  function costPrices() {
    var out = [];
    for (var i = 0; i < costLines.length; i++) {
      try {
        var o = costLines[i] && costLines[i].options ? costLines[i].options() : null;
        if (o && isFinite(o.price)) out.push(Number(o.price));
      } catch (e) {}
    }
    return out;
  }

  function costHitTest(clientY) {
    var wrap = $("klineChart");
    if (!wrap || !sCandle || cur.period === "t") return null;
    var r = wrap.getBoundingClientRect();
    var y = clientY - r.top;
    var best = null, bestD = 6;
    costPrices().forEach(function (p) {
      var cy = sCandle.priceToCoordinate(p);
      if (cy == null || !isFinite(cy)) return;
      var d = Math.abs(cy - y);
      if (d <= bestD) { bestD = d; best = { price: p, y: cy }; }
    });
    return best;
  }

  function ensureCostOverlay() {
    if (_costOverlay && document.body.contains(_costOverlay)) return _costOverlay;
    var d = document.createElement("div");
    d.id = "kCostDragTip";
    // 2026-10-21 知夏：止损拖拽提示改风险语义色（蓝=选中/系统色，红=风险动作）；虚线用 --danger-ink 保证在卡片底上 ≥4.5:1
    d.style.cssText = "position:fixed;z-index:130;pointer-events:none;display:none;height:0;border-top:1px dashed var(--danger-ink);";
    var s = document.createElement("span");
    s.style.cssText = "position:absolute;right:6px;top:-18px;padding:1px 6px;border-radius:4px;background:var(--danger);color:var(--danger-on);font-size:11px;font-weight:700;white-space:nowrap;";
    d.appendChild(s);
    document.body.appendChild(d);
    _costOverlay = d;
    return d;
  }

  function costDragPaint(clientY) {
    var wrap = $("klineChart");
    if (!wrap) return null;
    var r = wrap.getBoundingClientRect();
    var hp = (window.KLineApp && KLineApp.lcPriceAtY) ? KLineApp.lcPriceAtY(clientY) : null;
    var price = (hp && hp.price != null) ? Number(hp.price.toFixed(3)) : null;
    var ov = ensureCostOverlay();
    ov.style.display = "block";
    ov.style.left = r.left + "px";
    ov.style.width = r.width + "px";
    ov.style.top = (r.top + (clientY - r.top)) + "px";
    ov.firstChild.textContent = price == null ? "止损 —" : "止损 " + price.toFixed(2);
    return price;
  }

  function bindCostDrag() {
    var wrap = $("klineChart");
    if (!wrap || wrap.__costDragBound) return;
    wrap.__costDragBound = true;
    wrap.addEventListener("pointerdown", function (e) {
      if (e.button !== 0) return;
      var hit = costHitTest(e.clientY);
      if (hit) {
        _costDrag = { startY: e.clientY, price: hit.price };   // 记下成本线价位，用于判上拖/下拖
        try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
        e.preventDefault(); e.stopPropagation();      // 不触发图表平移
        costDragPaint(e.clientY);
        return;
      }
      // 2026-10-21 主人：止盈/止损线可拖拽改价（锁定时不可拖）
      var ch = condLineHit(e.clientY);
      if (!ch) return;
      if (condLocked(ch.type)) { setStatus((ch.type === "take_profit" ? "止盈" : "止损") + "线已锁定，双击解锁后再拖"); return; }
      _condDrag = { type: ch.type, startY: e.clientY, price: ch.price };
      try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
      e.preventDefault(); e.stopPropagation();
      costDragPaint(e.clientY);
    }, true);
    wrap.addEventListener("pointermove", function (e) {
      if (_costDrag || _condDrag) {
        e.preventDefault();
        costDragPaint(e.clientY);
        return;
      }
      var hit = costHitTest(e.clientY) || condLineHit(e.clientY);
      wrap.style.cursor = hit ? "ns-resize" : "";
    }, true);
    var _end = function (e) {
      if (_condDrag) {
        var cd = _condDrag; _condDrag = null;
        try { wrap.releasePointerCapture(e.pointerId); } catch (err) {}
        if (_costOverlay) _costOverlay.style.display = "none";
        if (Math.abs(e.clientY - cd.startY) < 3) return;
        var hp2 = (window.KLineApp && KLineApp.lcPriceAtY) ? KLineApp.lcPriceAtY(e.clientY) : null;
        if (!hp2 || hp2.price == null) return;
        var px2 = Number(hp2.price.toFixed(3));
        if (window.KOrder && typeof KOrder.moveCondLine === "function") {
          KOrder.moveCondLine(cd.type, px2);
          setStatus("已把" + (cd.type === "take_profit" ? "止盈" : "止损") + "线移到 " + px2.toFixed(2));
        }
        return;
      }
      if (!_costDrag) return;
      var d = _costDrag; _costDrag = null;
      try { wrap.releasePointerCapture(e.pointerId); } catch (err) {}
      if (_costOverlay) _costOverlay.style.display = "none";
      if (Math.abs(e.clientY - d.startY) < 3) return;   // 误触
      var hp = (window.KLineApp && KLineApp.lcPriceAtY) ? KLineApp.lcPriceAtY(e.clientY) : null;
      if (!hp || hp.price == null) { setStatus("这里不在价格区，无法设条件单"); return; }
      var price = Number(hp.price.toFixed(3));
      // 上拖（价高于成本线）= 止盈；下拖 = 止损
      var type = price > d.price ? "take_profit" : "stop_loss";
      if (window.KOrder && typeof KOrder.openCondAt === "function") {
        KOrder.openCondAt(price, type);
        setStatus("已按 " + price.toFixed(2) + " 打开" + (type === "take_profit" ? "止盈" : "止损") + "条件单");
      } else if (window.KOrder && typeof KOrder.openStopAt === "function") {
        KOrder.openStopAt(price);
        setStatus("已按 " + price.toFixed(2) + " 打开止损条件单");
      }
    };
    wrap.addEventListener("pointerup", _end, true);
    wrap.addEventListener("pointercancel", function () {
      _costDrag = null; _condDrag = null;
      if (_costOverlay) _costOverlay.style.display = "none";
    }, true);
    // 双击止盈/止损线 → 锁/解锁（防意外拖拽）
    wrap.addEventListener("dblclick", function (e) {
      var ch2 = condLineHit(e.clientY);
      if (ch2) { e.preventDefault(); e.stopPropagation(); toggleCondLock(ch2.type); }
    }, true);
  }

  function bindPanels() {
    var indPanel = $("kIndPanel"), toolPanel = $("kToolPanel"), bgPanel = $("kBgPanel");
    var toolToggle = $("kToolToggle"), bgToggle = $("kBgToggle");
    var minPanel = $("kMinPanel");
    var closeOthers = function (keep) { [indPanel, toolPanel, bgPanel, minPanel].forEach(function (p) { if (p && p !== keep) p.classList.remove("open"); }); };
    // 2026-10-19（主人：指标/分钟/多空都用右键设置）：
    //   左键 = 主操作（切周期/切模板/开关图层），右键 = 开对应设置面板。
    //   全部 ▾ 半边已删（不再有 k-split-gear）；面板为单例，右键哪个就编哪个。
    var openPanel = function (p) { if (!p) return; p.classList.toggle("open"); if (p.classList.contains("open")) closeOthers(p); };
    var bindCtx = function (el, fn) {
      if (!el) return;
      el.addEventListener("contextmenu", function (e) { e.preventDefault(); e.stopPropagation(); fn(e); });
    };
    // 分钟档（分段控件最后一格）：左键切到当前档；右键选周期
    var minPill = $("kMinPill");
    if (minPill) {
      minPill.onclick = function (e) { e.stopPropagation(); setMinutePeriod(cur.minutePick || "m15"); };
      bindCtx(minPill, function () { if (cur.isIndex) return; openPanel(minPanel); });
    }
    document.querySelectorAll("#kMinPanel [data-min]").forEach(function (b) {
      b.onclick = function (e) {
        e.stopPropagation();
        if (minPanel) minPanel.classList.remove("open");
        setMinutePeriod(b.dataset.min);
      };
    });
    // 指标模板①②（堆叠两层）：左键切模板、右键开设置（先切到该模板再开，面板编的就是它）
    document.querySelectorAll("#kTplStack > button[data-tpl]").forEach(function (b) {
      var i = +b.dataset.tpl;
      b.onclick = function (e) { e.stopPropagation(); switchTpl(i); };
      bindCtx(b, function () { openTplPanel(i); });
    });
    if (toolToggle && toolPanel) {
      toolToggle.onclick = function (e) { e.stopPropagation(); openPanel(toolPanel); };
      bindCtx(toolToggle, function () { openPanel(toolPanel); });
    }
    // 多空：左键开/关图层、右键选层级
    if (bgToggle) {
      bgToggle.onclick = function (e) {
        e.stopPropagation();
        DEFAULTS.bg.on = !DEFAULTS.bg.on;
        if (DEFAULTS.bg.on && !bgLevels().length) DEFAULTS.bg.levels.l2 = true;   // 开关打开时至少留一层，免得不显示白点
        saveSettings(); refreshBg(); syncBgUI();
      };
      bindCtx(bgToggle, function () { openPanel(bgPanel); });
    }
    // 右键即设置：首次打开时给三处按钮挂一次呼吸环提示（localStorage 记一次就永久只留静态圆点）
    try {
      if (!localStorage.getItem("kline_ctx_hint_v1")) {
        document.querySelectorAll("#klineModal .khead .k-r").forEach(function (el) { el.classList.add("hint"); });
        setTimeout(function () {
          document.querySelectorAll("#klineModal .khead .k-r").forEach(function (el) { el.classList.remove("hint"); });
          try { localStorage.setItem("kline_ctx_hint_v1", "1"); } catch (e) {}
        }, 5200);
      }
    } catch (e) {}
    document.addEventListener("click", function (e) {
      if (indPanel && !e.target.closest("#kTplWrap")) indPanel.classList.remove("open");
      if (toolPanel && !e.target.closest("#kToolWrap")) toolPanel.classList.remove("open");
      if (minPanel && !e.target.closest("#kMinWrap")) minPanel.classList.remove("open");
      if (bgPanel && !e.target.closest("#kBgWrap")) bgPanel.classList.remove("open");
    });
    document.querySelectorAll("#kBgPanel input[name=kBgLevel]").forEach(function (r) {
      r.onchange = function () {
        if (!DEFAULTS.bg.levels) DEFAULTS.bg.levels = { l2: false, l3: false, stock: false };
        DEFAULTS.bg.levels[r.value] = !!r.checked;
        if (r.checked) DEFAULTS.bg.on = true;   // 勾选任意一层即视为打开图层
        saveSettings(); refreshBg(); syncBgUI();
      };
    });
    syncBgUI();
    document.querySelectorAll("#kIndPanel .k-tab").forEach(function (b) {
      b.onclick = function () {
        document.querySelectorAll("#kIndPanel .k-tab").forEach(function (x) { x.classList.remove("on"); });
        b.classList.add("on");
        if ($("kIndMain")) $("kIndMain").style.display = b.dataset.t === "main" ? "block" : "none";
        if ($("kIndSub")) $("kIndSub").style.display = b.dataset.t === "sub" ? "block" : "none";
      };
    });
    var chips = $("kToolChips"), adjust = $("kToolAdjust"), cost = $("kToolCost"), bs = $("kToolBS");
    if (chips) chips.onchange = function () { DEFAULTS.tools.chips = chips.checked; saveSettings(); drawChips(); };
    if (adjust) adjust.onchange = function () { DEFAULTS.tools.adjust = adjust.checked; saveSettings(); if (lastBars.length) applyAdjust(toKLineData(lastBars)); };
    if (cost) cost.onchange = function () { DEFAULTS.tools.cost = cost.checked; saveSettings(); load(true); };
    var tpsl = $("kToolTPSL"), tpslOp = $("kToolTPSLOp");
    if (tpsl) tpsl.onchange = function () { DEFAULTS.tools.tpsl = tpsl.checked; saveSettings(); syncToolUI(); loadCondLines(true); };
    if (tpslOp) tpslOp.onchange = function () { DEFAULTS.tools.tpslOp = Number(tpslOp.value) || 0.35; saveSettings(); drawCondLines(); };
    if (bs) bs.onchange = function () { DEFAULTS.tools.bs = bs.checked; saveSettings(); load(true); };
    syncToolUI();
  // 价格范围（2026-10-19 主人：改用**右键拖拽**测距，原「按钮激活 + 左键拖」下线）
  //   工具面板里的旧按钮已删；这里只保留 clearRange 的对外入口（close 时调用）。
  //   旧 rangeArmed 标志已废（不删变量，仅供旧探针/调试读，恒 false）。
  rangeArmed = false;
    var clr = $("kDrawClear"); if (clr) clr.onclick = function () { if (drawings) { try { drawings.clear(); } catch (e) {} try { drawings.setTool(null); } catch (e) {} setStatus("划线已清除"); } };
    document.querySelectorAll("#kToolPanel .k-draw").forEach(function (b) {
      b.onclick = function () {
        if (!drawings) return;
        var want = b.dataset.d;                                  // 工具名（可能是别名）
        var base = _ddResolve(want);                             // 库认识的 kind
        document.querySelectorAll("#kToolPanel .k-draw").forEach(function (x) { x.classList.remove("on"); });
        // 2026-10-19：别名工具（hsegment/pct-line）库里没有对应 kind，直接 setTool 会变 null；
        //   故统一按 base kind 激活，并单独记住「当前工具名」供拖拽逻辑与菜单使用。
        if (_ddTool === want) { _ddTool = null; try { drawings.setTool(null); } catch (e) {} setStatus("划线：已退出"); }
        else {
          _ddTool = want;
          b.classList.add("on");
          try { drawings.setTool(base); } catch (e) {}
          setStatus("工具：" + b.textContent + "（左键按下拖动 · 松开完成）");
        }
        if (toolPanel) toolPanel.classList.remove("open");
      };
    });
  }

  // ================= 公共动作 =================
  function open(code, name, list) {
    _ensureEtfMap();
    // 2026-10-19 主人：ETF 不再「左键跳板块」，改为与个股一致——直接开自身 K 线。
    //   对应板块详情改从右键菜单进入（见 index.html _ctxItemsHtml 的 etfsector 项）。
    //   注：旧行为「无对应板块时只弹提示不给图」一并取消——ETF 自身 K 线已有源，不应被挡住。
    // 2026-11-05（标注 79）：先把上一只票的划线存起来，再换码（否则恢复时存到新票名下）。
    if (cur.code && cur.code !== code) saveDraw(cur.code);
    cur.code = code || null; cur.name = name || ""; cur.period = "d"; cur.lastFetch = 0;
    // 2026-10-19：板块/概念指数码（*.TI）→ 只走日/周蜡烛链（源=ths_index.db，无分钟/分时）。
    //   置 isIndex 供 setPeriod/subOn/drawChips/自选按钮统一守卫，不改任何个股链路。
    cur.isIndex = isIndexCode(cur.code);
    // 列表上下文（2026-10-07 主人：上下键切换同列表上/下一只）——顺序 = 调用方当前排序
    cur.list = (Array.isArray(list) && list.length > 1) ? list : null;
    cur.listIdx = -1;
    if (cur.list) { for (var li = 0; li < cur.list.length; li++) { if (cur.list[li] && cur.list[li].code === cur.code) { cur.listIdx = li; break; } } }
    if (cur.isIndex) cur.list = null;   // 板块指数不参与个股上下键切票
    lastBars = []; moreLeft = true; loadingMore = false; _view = {};
    clearRange();        // 2026-10-19：换票清测量（旧票的框/读数对新票无意义）
    // 2026-11-05（标注 79）：划线按票恢复（线段/矩形/文字/区间成交量 同一仓）。
    restoreDraw(cur.code);
    _suppressRange = Date.now() + 600;   // 防 setData 期间的 range change 把旧视口写回 _view（2026-10-07 切票视口异常）
    var m = $("klineModal"); if (!m) return;
    m.style.display = "flex";
    var title = $("klineTitle"); if (title) title.textContent = (cur.name ? cur.name + " " : "") + (cur.code || "") + (cur.list && cur.listIdx >= 0 ? "  " + (cur.listIdx + 1) + "/" + cur.list.length : "");
    // 2026-10-19：统一走 syncPeriodUI（含板块指数的分时/分钟置灰），不再只切 on
    syncPeriodUI();
    syncTplUI();
    if (!ready()) { setStatus("图表库未加载（vendor/lightweight-charts.standalone.production.js）"); return; }
    if (!ensureChart()) { setStatus("图表初始化失败"); return; }
    applyThemeStyles();
    resizeChart();
    refreshBg();          // 多空背景带（2026-10-07）：换股重取
    watchSyncBtn();       // 自选池按钮态（2026-10-07）：缓存命中即刷
    selPoolLoadSet();     // 选股池按钮态（2026-10-19）：仅在选股页显示
    watchLoadSet();       // 未加载则异步拉一次成员集合
    load(true);
  }
  function close() { saveDraw(cur.code); capturePaneHeights(); cur.code = null; cur.isIndex = false; hqHide(); var m = $("klineModal"); if (m) m.style.display = "none"; hideTip(); clearRange(); renderXLabel(null); }
  function setPeriod(p) {
    if (!cur.code || PERIOD_KEYS.indexOf(p) < 0) return;
    // 2026-10-19：板块指数分时无源（HQChart 走个股逐笔）→ 拦；周线放行（真去取，取不到图上提示）
    if (cur.isIndex && p !== "d" && p !== "w") {
      setStatus("板块指数暂无「" + (PERIOD_CN[p] || p) + "」数据，日线可用");
      return;
    }
    clearRange();        // 2026-10-19：切周期清测量（时间轴/价格尺度全变，旧框已失效）
    captureView();                       // 存下当前周期视口（各周期解耦）
    _switchPending = true;               // 下个周期的首次视口设置上锁（防继承上一周期缩放）
    _suppressRange = Date.now() + 2500;  // 切周期期间压住懒加载/捕获（防瞬时视口触发误加载）
    cur.period = p; cur.lastFetch = 0;
    lastBars = []; moreLeft = true; loadingMore = false;
    // 2026-10-12：分钟档默认「最新窗口」——用户从日/周点进来时清掉可能残留的锚定游标；
    //   锚定路径（点日K那根 → 切分钟档）走 setMinutePeriod()，它在调本函数前先设好游标。
    if (isMinute(p) && !cur._minuteAnchorPending) cur.minuteBefore = null;
    cur._minuteAnchorPending = false;
    syncPeriodUI();
    syncTplUI();
    if (p === "t") { cur.intradayDate = null; cur.intraday._viewSet = false; }
    // 时间轴显示时刻：分时与分钟档都要（分钟根一天多根，只显示日期会全挤成同一天）
    try { chart && chart.applyOptions({ timeScale: { timeVisible: (p === "t" || isMinute(p)), secondsVisible: false } }); } catch (e) {}
    refreshBg();          // 多空背景带（2026-10-07）：周期切换（分时隐藏）
    load(true);
  }
  // 周期按钮/分钟药丸选中态同步（2026-10-12）：主按钮 d/t/w 高亮；分钟档高亮药丸本体
  //   （分钟档不是 button[data-period]，故不能只靠 data-period 的 classList.toggle）。
  function syncPeriodUI() {
    var p = cur.period;
    document.querySelectorAll("#klineModal button[data-period]").forEach(function (b) {
      b.classList.toggle("on", b.dataset.period === p);
      // 板块指数：分时不可用 → 置灰（真禁用，不靠视觉假装）
      b.disabled = !!cur.isIndex && b.dataset.period === "t";
      // 2026-10-19 主人：周线**不置灰**——上游随时可能修好，按钮保持可点；
      //   取不到时由服务端 period_unavailable 驱动「图上提示」，可用时自然就画出周线。
      if (b.dataset.period === "t" && cur.isIndex) b.title = "板块指数暂无分时数据";
      else b.title = "";
    });
    var pill = $("kMinPill");
    if (pill) {
      pill.classList.toggle("on", isMinute(p));
      // 板块指数无分钟数据 → 置灰且不可开面板（与分时按钮同口径）
      pill.disabled = !!cur.isIndex;
      pill.title = cur.isIndex ? "板块指数暂无分钟数据" : "左键：切到当前分钟档 · 右键：选分钟周期";
    }
    var main = $("kMinMain");
    if (main) main.textContent = MINUTE_CN[cur.minutePick] || MINUTE_CN.m15;
    document.querySelectorAll("#kMinPanel [data-min]").forEach(function (b) { b.classList.toggle("on", b.dataset.min === cur.minutePick); });
  }
  // 分钟档切换（2026-10-12）：药丸右半下拉选中 → 走既有蜡烛链（setPeriod + load）。
  //   锚定参数 anchor8（可选，'YYYYMMDD'）：点日K某根切分钟档时传入 → 请求 before=该日+1，
  //   使窗口右端落在锚定日末根（后端 before 语义：严格取 date < before 的末 limit 根）。
  function setMinutePeriod(p, anchor8) {
    if (MINUTE_KEYS.indexOf(p) < 0) return;
    cur.minutePick = p;
    var a = anchor8 ? String(anchor8).replace(/\D/g, "").slice(0, 8) : "";
    cur.minuteBefore = (a.length === 8) ? nextDate8(a) : null;
    cur._minuteAnchorPending = true;   // 让 setPeriod 不清掉刚设好的游标
    if (cur.period === p) {
      // 已是该档（仅换锚定/重取）→ 直接重载，不走 setPeriod 的视口锁
      cur._minuteAnchorPending = false;
      cur.lastFetch = 0;
      syncPeriodUI();
      load(true);
      return;
    }
    setPeriod(p);
  }
  // 指标模板（2026-10-07）：点文字切换、点齿轮编辑
  function syncTplUI() {
    var act = DEFAULTS.tpl.active;
    // 2026-10-19：模板按钮改为堆叠两层（#kTplStack > button[data-tpl]），不再用 .k-split
    document.querySelectorAll("#klineModal #kTplStack > button[data-tpl]").forEach(function (b) { b.classList.toggle("on", +b.dataset.tpl === act); });
  }
  function switchTpl(i) {
    if (i !== 0 && i !== 1) return;
    if (DEFAULTS.tpl.active === i) return;
    DEFAULTS.tpl.active = i;
    DEFAULTS.main = DEFAULTS.tpl.saved[i].main;
    DEFAULTS.sub = DEFAULTS.tpl.saved[i].sub;
    saveSettings();
    renderMainList(); renderSubList();
    syncTplUI();
    if (chart && lastBars.length && cur.period !== "t") {
      var kd = toKLineData(lastBars);
      buildMain(kd);
      lastInd = calcInd(kd); lastRsi = Ti(kd, rsiPeriods());
      buildSubs(kd, lastInd, lastRsi);
      renderLegend();
    }
  }
  function openTplPanel(i) {
    if (DEFAULTS.tpl.active !== i) switchTpl(i);
    var p = $("kIndPanel"); if (p) p.classList.add("open");
  }
  function refreshData() { if (!cur.code) return; cur.forceRefresh = true; cur.lastFetch = 0; setStatus("强制刷新中…"); load(true); }
  // 上下键切换（2026-10-07）：按打开时的列表顺序取上/下一只（顺序 = 调用方当前排序）
  function navList(dir) {
    if (!cur.list || cur.list.length < 2 || cur.listIdx < 0) { setStatus("当前无列表上下文，不能上下切换"); return; }
    var i = cur.listIdx + dir;
    if (i < 0 || i >= cur.list.length) { setStatus(dir > 0 ? "已是最后一只" : "已是第一只"); return; }
    var it = cur.list[i] || {};
    var keep = cur.period, keepMin = cur.minutePick;
    open(it.code, it.name || "", cur.list);
    // 2026-10-19 主人：翻页不改变周期（open 内部会把周期重置为日线，这里恢复）
    if (keep && keep !== "d") {
      if (isMinute(keep)) setMinutePeriod(keepMin || keep);
      else setPeriod(keep);
    }
  }
  function syncToolUI() {
    var c = $("kToolCost"), b = $("kToolBS"), t = $("kToolTPSL"), o = $("kToolTPSLOp");
    if (c) c.checked = !!DEFAULTS.tools.cost;
    if (b) b.checked = DEFAULTS.tools.bs !== false;
    if (t) t.checked = !!DEFAULTS.tools.tpsl;
    if (o) o.value = String(DEFAULTS.tools.tpslOp || 0.35);
  }
  function toggleBS() { DEFAULTS.tools.bs = !(DEFAULTS.tools.bs !== false); saveSettings(); syncToolUI(); load(true); }
  function setBS(v) { DEFAULTS.tools.bs = !!v; saveSettings(); syncToolUI(); load(true); }
  function toggleCost() { DEFAULTS.tools.cost = !DEFAULTS.tools.cost; saveSettings(); syncToolUI(); load(true); }
  function setCostVisible(v) { DEFAULTS.tools.cost = !!v; saveSettings(); syncToolUI(); load(true); }
  function setTpslVisible(v) { DEFAULTS.tools.tpsl = !!v; saveSettings(); syncToolUI(); loadCondLines(true); }
  function applyThemeStyles() {
    var p = palette(); var sig = palSignature(p); var changed = (sig !== palSig); pal = p; palSig = sig;
    if (!chart) return;
    try {
      chart.applyOptions({
        layout: { background: { type: "solid", color: "transparent" }, textColor: p.dim },
        grid: { vertLines: { color: p.grid }, horzLines: { color: p.grid } },
        rightPriceScale: { borderColor: p.grid }, timeScale: { borderColor: p.grid },
        // 2026-10-30（主人标注 50）：同上，光标虚线改 p.dim
        crosshair: { vertLine: { color: p.dim, labelBackgroundColor: p.tag }, horzLine: { color: p.dim, labelBackgroundColor: p.tag } }
      });
      sCandle.applyOptions(candleOptions(p));
      sYellow.applyOptions({ color: p.line1 }); sWhite.applyOptions({ color: p.white });
    } catch (e) {}
    if (changed && lastBars.length && cur.period !== "t") { var kd = toKLineData(lastBars); buildMain(kd); rebuildSubs(); }
    if (changed && bgPrim && bgPrim.S.requestUpdate) { try { bgPrim.S.requestUpdate(); } catch (e) {} }   // 主题换色 → 背景带重绘
  }

  // ================= 调试探针 =================
  function debugMarkers() { return { lastMarkerCount: _lastMarkerCount, lastOverlayOk: _lastMarkerCount, lastOverlayErr: 0, lastMode: (cur.period === "t" ? "line" : "candle") }; }
  function debugVisible() {
    if (!chart) return null;
    try { var vr = chart.timeScale().getVisibleLogicalRange(); var bs = null; try { bs = chart.options().timeScale.barSpacing; } catch (e2) {} return vr ? { from: vr.from, to: vr.to, count: vr.to - vr.from, barSpace: bs } : null; } catch (e) { return null; }
  }
  function debugChartState() {
    if (!chart) return null;
    try { var tsv = (typeof chart.options === "function") ? chart.options().timeScale : null; return { candleType: (cur.period === "t" ? "line" : "candle"), timeVisible: tsv ? !!tsv.timeVisible : null, period: cur.period, lastMode: (cur.period === "t" ? "line" : "candle") }; } catch (e) { return { err: e.message }; }
  }
  function debugClick() { return { subscribed: !!(chart && chart._clickSubscribed !== false), intradayDate: cur.intradayDate || null, period: cur.period, fired: _clickFired, lastTs: _clickLastTs }; }
  function debugIntraday() { var st = cur.intraday || {}; return { single: true, date: (cur.intradayMeta && cur.intradayMeta.end) || null, points: lastIntradayCount, soft: !!st.soft, anchorDay: cur.intradayDate || null }; }
  // 2026-10-12 分时改单日语义，多日左右拖加载（intradayLoadLeft/Right）已随 multi 链路下线（主人拍板舍弃）。
  function hitTestChart(clientX, clientY) {
    try {
      var box = $("klineChart"); if (!box || !chart || !sCandle) return false;
      var r = box.getBoundingClientRect(); var x = clientX - r.left, y = clientY - r.top;
      var logical = chart.timeScale().coordinateToLogical(x); if (logical == null) return false;
      var data = (typeof sCandle.data === "function") ? sCandle.data() : [];
      var i = Math.round(logical); if (i < 0 || i >= data.length) return false;
      var bar = data[i]; if (!bar) return false;
      var yHi = sCandle.priceToCoordinate(bar.high), yLo = sCandle.priceToCoordinate(bar.low);
      if (yHi == null || yLo == null) return false;
      var top = Math.min(yHi, yLo), bot = Math.max(yHi, yLo);
      return y >= top - 2 && y <= bot + 2;
    } catch (e) { return false; }
  }

  // ================= 初始化 =================
  function init() {
    var m = $("klineModal"); if (!m) return;
    document.addEventListener("keydown", function (e) {
      if (m.style.display === "none" || m.style.display === "") return;
      if (e.key === "Escape") { close(); return; }
      if (e.key === "ArrowUp" || e.key === "ArrowDown") {
        var t = e.target;
        if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) return;   // 输入框里不劫持
        e.preventDefault();
        navList(e.key === "ArrowDown" ? 1 : -1);
      }
    });
    (function poll() {
      if (m.style.display === "flex" && cur.code && !document.hidden) load(false);
      setTimeout(poll, curRefreshMs());
    })();
    // 回前台立即补一轮（页面可能已隐藏很久，不要等下一个 3s/30s 节拍）
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && m.style.display === "flex" && cur.code) { cur.lastFetch = 0; load(true); }
    });
    if (typeof MutationObserver !== "undefined" && document.documentElement) {
      try { new MutationObserver(function () {
        try { applyThemeStyles(); } catch (e) {}
        try { if (hqVisible) hqApplyTdxAuctionStyle(); } catch (e) {}
        // HQChart 主配色跟随主题（2026-10-20 · 05）：改共享资源 → 实例 ReloadResource 逐画笔重抄 → Draw
        try { if (hqVisible && hqChart) hqApplyThemeResource(); } catch (e) {}
      }).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] }); } catch (e) {}
    }
    bindPanels();
  }
  if (typeof document !== "undefined" && $("klineModal")) {
    try {
      loadSettings();
      init();
      _ensureEtfMap();
      renderMainList(); renderSubList();
      var chipsEl = $("kToolChips"), adjEl = $("kToolAdjust"), tpslEl = $("kToolTPSL"), tpslOpEl = $("kToolTPSLOp");
      if (chipsEl) chipsEl.checked = !!DEFAULTS.tools.chips;
      if (adjEl) adjEl.checked = DEFAULTS.tools.adjust !== false;
      if (tpslEl) tpslEl.checked = !!DEFAULTS.tools.tpsl;
      if (tpslOpEl) tpslOpEl.value = String(DEFAULTS.tools.tpslOp || 0.35);
      loadBackendSettings();
    } catch (e) {}
  }

  // ================= 自选池（2026-10-07 主人） =================
  // K 线弹窗「☆ 自选」：加/移自选池（POST /api/watchlist/add|remove）。
  // 成员集合缓存于 window.__watchSet（与 index.html 自选池 Tab 共享，避免重复拉取）。
  function watchSyncBtn() {
    var b = $("btnWatch"); if (!b) return;
    // 2026-10-19：板块指数的自选走「板块组」，与个股 toggleWatch 不同源 → 直接隐藏，不误导
    if (cur.isIndex) { b.style.display = "none"; return; }
    b.style.display = "";
    var ts = cur.code;
    var on = !!(window.__watchSet && ts && window.__watchSet.has(ts));
    b.textContent = on ? "★ 已自选" : "☆ 自选";
    b.classList.toggle("on", on);
    b.title = on ? "点击移出自选池" : "点击加入自选池";
  }
  function watchLoadSet(force) {
    // 2026-11-13：返回 promise —— 原先 fire-and-forget，`watchReload()` 的 await 会立即完成，
    //   调用方读到的还是空/旧缓存（实测：菜单里 1112 组看不到、池内票没标识就是这条）。
    if (window.__watchSet && !force) { watchSyncBtn(); return Promise.resolve(); }
    return getJson("/api/watchlist.json").then(function (d) {
      var items = (d && d.items) || [];
      var groups = (d && d.groups) || [];
      // 2026-11-02 主人：右键「加入自选」要能选到具体分组 —— 分组清单与每票所在组跟成员集
      //   一次拉齐（同一份 /api/watchlist.json），菜单不再二次请求、也不会出现“菜单已开、组还没来”。
      window.__watchGroups = groups.filter(function (g) { return g && g.kind === "stock"; })
        .sort(function (a, b) { return (+a.order || 0) - (+b.order || 0); });
      window.__watchGroupOf = {};
      window.__watchSet = new Set();
      items.forEach(function (x) {
        if (!x || x.kind !== "stock" || !x.code) return;
        window.__watchSet.add(x.code);
        window.__watchGroupOf[x.code] = x.group || "";
      });
      watchSyncBtn();
    }).catch(function () { window.__watchSet = new Set(); watchSyncBtn(); });
  }
  // 自选分组读口 / 加入口（供右键菜单：加入时指定分组，已在池内则改组）
  // 强制重拉（2026-11-13 主人：菜单里看不到新建的分组 / 已在池的票没标识）——
  //   缓存原先只在弹窗首次打开时拉一次，弹窗开着期间别处改了池子，菜单就是旧快照。
  function watchReload() {
    window.__watchSet = null;
    window.__watchGroups = null;
    return watchLoadSet(true);
  }
  function watchGroupsList() { return window.__watchGroups || null; }
  function watchGroupOfCode(code) { return (window.__watchGroupOf || {})[code] || ""; }
  function watchIsIn(code) { return !!(window.__watchSet && code && window.__watchSet.has(code)); }
  function watchAddTo(code, name, gid) {
    if (!code) return Promise.reject(new Error("无代码"));
    var body = { kind: "stock", code: code, name: name || "" };
    if (gid) body.group = gid;
    return fetch("/api/watchlist/add", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) {
        return r.json().then(function (j) {
          if (!r.ok) throw new Error((j && j.detail) || ("HTTP " + r.status));
          return j;
        });
      })
      .then(function (j) {
        if (!window.__watchSet) window.__watchSet = new Set();
        window.__watchSet.add(code);
        if (!window.__watchGroupOf) window.__watchGroupOf = {};
        window.__watchGroupOf[code] = (j && j.group) || gid || "";
        watchSyncBtn();
        try { if (window.onWatchlistChanged) window.onWatchlistChanged(); } catch (e) {}
        return j;
      });
  }
  function watchToggle() {
    var ts = cur.code; if (!ts) return;
    var on = !!(window.__watchSet && window.__watchSet.has(ts));
    var url = on ? "/api/watchlist/remove" : "/api/watchlist/add";
    var body = on ? { code: ts } : { kind: "stock", code: ts, name: cur.name || "" };
    fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json(); })
      .then(function () {
        if (!window.__watchSet) window.__watchSet = new Set();
        if (on) window.__watchSet.delete(ts); else window.__watchSet.add(ts);
        watchSyncBtn();
        try { if (window.onWatchlistChanged) window.onWatchlistChanged(); } catch (e) {}
      }).catch(function (e) { alert("自选操作失败：" + e.message); });
  }

  // ================= 当日选股池（2026-10-19 主人） =================
  // 需求：在选股页浏览、用 ↑↓ 切票时，能把当前票一键放进「当日选股池」，不用退回表格再点。
  //   只在 `#panel-selection` 处于 active（选股页可见）时显示——别处打开 K 线不出现，
  //   避免做成「到处都能加」导致池子被随手塞。
  //   成员集合缓存 window.__selPoolSet（与 index.html 选股页同源 /api/selection_pool）。
  function selPoolPageOn() {
    // 两种判据取或：index.html 的全局 active（当前 Tab key）+ section 的 .active 类。
    //   同时用是因为 Tab 切换走 activate()（两者一起变），任何一条更严都会在边界上误判成「不在选股页」。
    try { if (typeof active !== "undefined" && active === "selection") return true; } catch (e) {}
    var el = document.getElementById("panel-selection");
    return !!(el && el.classList.contains("active"));
  }
  function selPoolSyncBtn() {
    var b = $("btnSelPool"); if (!b) return;
    if (cur.isIndex || !selPoolPageOn()) { b.style.display = "none"; return; }
    b.style.display = "";
    var on = !!(window.__selPoolSet && cur.code && window.__selPoolSet.has(cur.code));
    b.textContent = on ? "★ 已入选股池" : "＋选股池";
    b.classList.toggle("on", on);
    b.title = on ? "点击移出当日选股池" : "把当前票加入当日选股池（选股页可见）";
  }
  function selPoolLoadSet() {
    if (window.__selPoolSet) { selPoolSyncBtn(); return; }
    getJson("/api/selection_pool").then(function (d) {
      window.__selPoolSet = new Set(((d && d.items) || []).map(function (x) { return x.code; }));
      selPoolSyncBtn();
    }).catch(function () { window.__selPoolSet = new Set(); selPoolSyncBtn(); });
  }
  // 取该票在选股页里的战法组/信号码（写进池条目，复盘引用要用；找不到就留空，不猜）
  function selPoolRowOf(code) {
    var out = { group: "", sig: "" };
    try {
      var d = window._selCache || {};
      var c6 = String(code || "").split(".")[0];
      var gs = d.groups || [];
      for (var i = 0; i < gs.length; i++) {
        var rows = gs[i].rows || [];
        for (var k = 0; k < rows.length; k++) {
          if (rows[k].code6 === c6) {
            out.group = rows[k].group || gs[i].key || "";
            out.sig = rows[k].sig || "";
            return out;
          }
        }
      }
      if (typeof selGroup !== "undefined" && selGroup) out.group = selGroup;
    } catch (e) {}
    return out;
  }
  function selPoolToggle() {
    var ts = cur.code; if (!ts || cur.isIndex) return;
    var b = $("btnSelPool"); if (b) b.disabled = true;
    var on = !!(window.__selPoolSet && window.__selPoolSet.has(ts));
    var url = on ? "/api/selection_pool/remove" : "/api/selection_pool/add";
    var body;
    if (on) {
      body = { code: ts };
    } else {
      var r = selPoolRowOf(ts);
      body = { code: ts, name: cur.name || "", group: r.group, sig: r.sig };
    }
    fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (x) { return x.json(); })
      .then(function (j) {
        if (!j || j.ok === false) { alert("选股池操作失败：" + JSON.stringify(j)); return; }
        if (!window.__selPoolSet) window.__selPoolSet = new Set();
        if (on) window.__selPoolSet.delete(ts); else window.__selPoolSet.add(ts);
        selPoolSyncBtn();
        // 选股页若正开着 → 刷新池子计数（不整页重拉，避免打断滚动）
        try {
          if (window._selCache && window._selCache.pool && Array.isArray(j.items)) {
            window._selCache.pool.items = j.items;
            window._selCache.pool.count = j.count;
            if (typeof renderSelection === "function") renderSelection(window._selCache);
          }
        } catch (e) {}
      })
      .catch(function (e) { alert("选股池操作失败：" + e.message); })
      .finally(function () { if (b) b.disabled = false; });
  }

  // ================= 导出（契约冻结） =================
  window.KLineApp = {
    toTs: toTs, toKLineData: toKLineData, yellowWhiteCalc: yellowWhiteCalc, payloadToChart: payloadToChart,
    etfSectorOf: etfSectorOf,   // 2026-10-19：ETF→板块映射查询（右键菜单「打开对应板块」用）
    mergeMf: mergeMf, mfByDay: function () { return mfByDay; },   // 2026-10-16 主力动向（供 node harness）
    dongnengCalc: dongnengCalc,   // 2026-11-02 动能K 染色算子（纯函数，供 node harness 对拍）
    subOn: subOn, reconcileSubOrder: reconcileSubOrder, buildSubsPlan: buildSubsPlan,   // 2026-10-16 副图计划（供 node harness）
    legendRows: legendRows,   // 2026-10-16 图例行（供 node 断言「图例=图元同色」）
    subPaneOrder: function () { return DEFAULTS.sub.paneOrder.slice(); },
    // 2026-11-02：双击副图放大 —— 只读探针（供 CDP/node 验收量窗高与放大态）
    paneHeights: function () { return paneHeightsNow(); },
    paneSolo: function () { return _paneSolo; },
    amvPctCalc: amvPctCalc,   // 2026-11-02 活跃市值历史分位（纯函数，供 node harness 对拍）
    amvPctSmooth: amvPctSmooth,   // 分位平滑（SMA）
    subDefs: function () { return SUB_DEFS.map(function (d) { return d.key; }); },
    applySettings: function (o) { mergeSettings(o); },
    // 2026-10-30（主人：主图设置进右键菜单）：读写 tools 开关（筹码/复权/成本线/买卖点/止盈止损）
    toolsState: function () {
      return { chips: !!DEFAULTS.tools.chips, adjust: DEFAULTS.tools.adjust !== false,
        cost: !!DEFAULTS.tools.cost, bs: DEFAULTS.tools.bs !== false, tpsl: !!DEFAULTS.tools.tpsl,
        dn: !!DEFAULTS.tools.dn };
    },
    setTools: function (o) {
      if (!o || typeof o !== "object") return;
      var changed = false;
      ["chips", "adjust", "cost", "bs", "tpsl", "dn"].forEach(function (k) {
        if (typeof o[k] === "boolean" && DEFAULTS.tools[k] !== o[k]) { DEFAULTS.tools[k] = o[k]; changed = true; }
      });
      if (!changed) return;
      saveSettings();
      try { if (typeof syncToolUI === "function") syncToolUI(); } catch (e) {}
      try { if (typeof drawChips === "function") drawChips(); } catch (e) {}
      try { load(true); } catch (e) {}   // 与工具面板勾选同一条重载路径（复权/成本/买卖点/止盈止损）
    },
    // 2026-10-30（标注 60）：弹窗首绘时容器尺寸还没稳定，LC 会把视口还原成「全部 K 线」，
    //   表现为左对齐显示最旧一根。壳在弹窗显示后调一次本方法，把视口拉回最近 N 根。
    resetView: function () { try { applyDefaultVisibleBars(viewN()); } catch (e) {} },
    // 2026-10-16 拖动排序（纯函数 + 顺序读写，供 node 断言）
    reorderList: reorderList, dropMove: dropMove,
    setSubPaneOrder: function (arr) { DEFAULTS.sub.paneOrder = (arr || []).slice(); },
    mainOrder: function () { return (DEFAULTS.main.mainOrder || []).slice(); },
    setMainOrder: function (arr) { DEFAULTS.main.mainOrder = (arr || []).slice(); },
    reconcileMainOrder: reconcileMainOrder,
    snapshotSub: function () { return JSON.parse(JSON.stringify(DEFAULTS.tpl.saved[DEFAULTS.tpl.active].sub)); },
    resolveCssVar: resolveCssVar, palette: palette, toTsMinute: toTsMinute, intradayToKLineData: intradayToKLineData,
    intradayDaysToKLineData: intradayDaysToKLineData, avgLineCalc: avgLineCalc, buildTradeMarkers: buildTradeMarkers,
    sectorToKLineData: sectorToKLineData, amvCalc: amvCalc, tsToDate8: tsToDate8, hexToRgba: hexToRgba,
    open: open, close: close, setPeriod: setPeriod, switchTpl: switchTpl, navList: navList, load: load,
    toggleWatch: watchToggle, watchSet: function () { return window.__watchSet; },
    // 2026-11-02：右键菜单选分组用（groups=股票类分组清单，groupOf=该票当前所在组）
    watchGroups: watchGroupsList, watchGroupOf: watchGroupOfCode, isWatched: watchIsIn,
    watchAddTo: watchAddTo, watchLoad: watchLoadSet, watchReload: watchReload,
    toggleSelPool: selPoolToggle, selPoolSet: function () { return window.__selPoolSet; },
    applyThemeStyles: applyThemeStyles, refreshData: refreshData, toggleBS: toggleBS, toggleCost: toggleCost, setBS: setBS,
    setCostVisible: setCostVisible, setTpslVisible: setTpslVisible,
    debugVisible: debugVisible, debugMarkers: debugMarkers, debugChartState: debugChartState, debugClick: debugClick,
    // 2026-10-28：划线调试探针（区间成交量排查用：bars 数量 / 对象是否带 vp）
    ddState: function () {
      try {
        var out = { tool: _ddTool, count: drawings ? drawings.list.length : 0, items: [], bars: -1 };
        if (drawings) {
          out.items = drawings.list.map(function (d) {
            return { kind: d.kind, points: (d.points || []).length, hasVp: !!(d.style && d.style.vp), vpRows: d.style && d.style.vp ? d.style.vp.rows : null, pts: (d.points || []).map(function (p) { return p && p.time; }) };
          });
          try { var bb = drawings.coords.bars(); out.bars = bb ? bb.length : -1; out.barsVol = bb && bb.length ? bb[bb.length - 1].volume : null; out.t0 = bb && bb.length ? bb[0].time : null; out.t1 = bb && bb.length ? bb[bb.length - 1].time : null; } catch (e) { out.bars = "err:" + e.message; }
        }
        return out;
      } catch (e) { return { err: e.message }; }
    },
    debugIntraday: debugIntraday, hitTestChart: hitTestChart,   // 2026-10-12 intradayLoadLeft/Right 随多日语义下线
    // 2026-10-13 分时改 HQChart：探针供无头验收/排障（hqState=引擎回读，hqAlive=实例与容器态）
    hqState: function () { return hqLastProbe; },
    hqPriceAtY: hqPriceAtY,   // 2026-10-21 下单模块：光标 Y → 主图价格（不可用返回 null）
    hqPrevClose: function () { return hqPayload ? (Number(hqPayload.prev_close) || 0) : 0; },
    lcPriceAtY: lcPriceAtY,   // 2026-10-21 下单模块：蜡烛图（日/周/分钟）价格反解
    setCondPreview: setCondPreview, clearCondPreview: clearCondPreview,   // 2026-10-21 条件单触发价预览线
    setOrderPreview: setOrderPreview, clearOrderPreview: clearOrderPreview,   // 下单价格预览线
    setExtraLines: setExtraLines, clearExtraLines: clearExtraLines,           // 成本/委托/条件单线
    onBarsLoaded: null,      // 由 kline_order 绑定：数据/周期重建后重挂附加线（否则价标标记会消失）
    condPreviewPrice: function () { try { return _condPrev ? _condPrev.options().price : null; } catch (e) { return null; } },
    condLineCount: function () { return condLineObjs.length; },   // 止盈止损线探针
    hqFrameProbe: hqFrameProbe,   // 同上：坐标几何调试探针（价格轴标定）
    hqAlive: function () {
      var el = $("hq_minute");
      return {
        hasChart: !!hqChart, symbol: hqSymbol, date: hqDate,
        containerShown: !!(el && el.style.display !== "none" && el.style.display !== ""),
        canvasCount: el ? el.getElementsByTagName("canvas").length : 0,
        bsMarkers: hqBsCount,
        lcShown: (function () { var b = $("klineChart"); return !!(b && b.style.display !== "none"); })(),
      };
    },
    stylesA: function () { return chartOptions(pal || palette()); },
    stylesIntraday: function () { return chartOptions(pal || palette()); },
    indicatorSpecs: function () { return lineOptions((pal || palette()).line1, 1); },
    amvSpec: function () { return lineOptions((pal || palette()).up, 1.5); },
    bsOverlaySpec: function (m) { return { time: lcTime(m.timestamp), position: m.side === "BUY" ? "belowBar" : "aboveBar", color: m.color, shape: m.side === "BUY" ? "arrowUp" : "arrowDown", text: m.text }; },
    costOverlaySpec: function (it) { return { price: it.price, color: it.color, lineWidth: 1, lineStyle: LC.LineStyle.Dashed, axisLabelVisible: true, title: it.text }; },
    // B2 扩展（面板状态，供调试/B4）
    settings: function () { return DEFAULTS; },
    __lc: function () {
      return {
        chart: chart, candle: sCandle, bars: function () { return lastBars; }, period: function () { return cur.period; },
        subInd: function () { return cur.subInd; }, tpl: function () { return DEFAULTS.tpl.active; }, list: function () { return cur.list ? cur.list.length : 0; }, listIdx: function () { return cur.listIdx; }, panes: function () { return chart ? chart.panes().length : 0; },
        subPanes: function () { return subPanes; }, mainSeries: function () { return mainSeries; }, subSeries: function () { return subSeries; },
        markers: function () { return _lastMarkerCount; }, trades: function () { return cur.trades.length; },
        moreLeft: function () { return moreLeft; }, loadingMore: function () { return loadingMore; }, loadMore: function () { loadMoreLeft(); },
        cost: function () { return cur.cost; }, costLines: function () { return costLines.length; },
        adj: function () { return lastAdjEvents.length; }, chips: function () { var cv = $("kchipCanvas"); return cv ? cv.style.display : null; },
        chipsBox: function () { var cv = $("kchipCanvas"), box = $("klineChart"); return (cv && box) ? { left: cv.style.left, top: cv.style.top, w: cv.style.width, h: cv.style.height, chartTop: box.offsetTop, chartLeft: box.offsetLeft, chartW: box.clientWidth } : null; },
        chipsAt: function (i) { drawChips(i); return "ok"; },
        adjEvents: function () { return lastAdjEvents.map(function (e) { return { date: e.date, time: e.time, x: (chart ? chart.timeScale().timeToCoordinate(e.time) : null) }; }); },
        adjHit: function (x, y) { var e = adjHitTest(x, y); return e ? e.date : null; },
        adjShown: function () { var b = $("kAdjInfo"); return b ? b.style.display : null; },
        simClick: function (x, y) { var t = (lastKd && lastKd.length) ? lcTime(lastKd[lastKd.length - 1].timestamp) : null; onChartClick({ time: t, point: { x: x, y: y } }); return $("kAdjInfo") ? $("kAdjInfo").style.display : null; },
        // 调试钩子：直接按日期开历史分时（等价于点日K那根，跳过坐标命中判定，便于无头验证锚定日）
        openIntradayDay: function (d8) { cur.intradayDate = d8 ? String(d8) : null; cur.period = "t"; cur.lastFetch = 0; cur.intraday._viewSet = false; _switchPending = true; _suppressRange = Date.now() + 2500; load(true); return cur.intradayDate; },
        applyLog: function () { return _applyLog; },
        clearGuards: function () { _viewLock = null; _suppressRange = 0; return true; },   // 调试钩子：模拟用户拖拽，解除切周期守卫
        simCross: function (i, mode) {
          var kd = lastKd; if (!kd || i < 0 || i >= kd.length) return null;
          var b = kd[i], t = lcTime(b.timestamp);
          if (cur.period === "t") {
            var yv = (sPrice && b.close != null) ? sPrice.priceToCoordinate(b.close) : null;
            if (yv == null || !isFinite(yv)) yv = 120;
            var yy = (mode === "far") ? yv - 300 : yv;
            onCrosshairMove({ time: t, point: { x: 300, y: yy }, seriesData: new Map(sPrice ? [[sPrice, { value: b.close }]] : []) });
            return $("kTip") ? $("kTip").style.display : null;
          }
          if (!sCandle) return null;
          var yHi = sCandle.priceToCoordinate(b.high), yLo = sCandle.priceToCoordinate(b.low);
          var y = (mode === "far") ? (Math.min(yHi, yLo) - 200) : (yHi + yLo) / 2;
          onCrosshairMove({ time: t, point: { x: 300, y: y }, seriesData: new Map([[sCandle, b]]) });
          return $("kTip") ? $("kTip").style.display : null;
        },
        drawings: function () { return drawings ? (drawings.drawings ? drawings.drawings().length : -1) : -1; },
        // 区间成交量分钟档自检（调试用）：bars=合并后根数；days/gran=分钟覆盖了几天、各档几天
        vpInfo: function () {
          var b = _vpBars(), done = 0, gran = {};
          Object.keys(_vpDays).forEach(function (k) {
            if (_vpDays[k] && _vpDays[k].complete) { done++; gran[_vpDays[k].p] = (gran[_vpDays[k].p] || 0) + 1; }
          });
          var need = _vpNeedDays(), miss = [];
          for (var i = 0; i < need.length; i++) if (!(_vpDays[need[i]] && _vpDays[need[i]].complete)) miss.push(need[i]);
          return { bars: b.length, days: done, gran: gran, need: need.length, miss: miss, log: _vpLog };
        },
        // 区间成交量分档自检：每条划线的已存 rows vs 现在按像素算出来的 rows（调试/排障用）
        vpDrawings: function () {
          var out = [], l = [];
          try { l = drawings ? (drawings.drawings() || []) : []; } catch (e) { return [{ err: String(e) }]; }
          for (var i = 0; i < l.length; i++) {
            var d = l[i];
            if (!d || d.kind !== "fixed-range-volume-profile") continue;
            out.push({
              id: d.id,
              rows: d.style && d.style.vp ? d.style.vp.rows : null,
              auto: _vpAutoRows(d.points),
              stable: _vpStableRows(d.points),
              pts: (d.points || []).length,
              t0: d.points && d.points[0] ? d.points[0].time : null,
              t1: d.points && d.points[1] ? d.points[1].time : null
            });
          }
          return out;
        },
        // 价值区三线价格（与库同口径；调试/排障用）
        rangeVp: function () { return _rangeVp; },
        rangeDist: function () { return _rangeDebug; },
        vpTrace: function () { return _vpTrace.slice(); },
        chanBands: function () { return (chanPrim && chanPrim.S && chanPrim.S.bands) ? chanPrim.S.bands : []; },
        // 缠论分层自检（2026-11-13 · 01 验收用）：图元里到底挂了多少合并K / 分型 / 买卖点
        chanLayers: function () {
          var S = chanPrim && chanPrim.S;
          if (!S) return { attached: false };
          var fmt = function (list) {
            return (list || []).map(function (e) {
              return { kind: e.kind, side: e.side, left: !!e.left, price: e.price, t: S.times[e.i] || null, confirmed: e.confirmed !== false };
            });
          };
          return {
            attached: true, mergeWidth: S.mergeWidth,
            merges: (S.merges || []).length, fractals: (S.fractals || []).length,
            boxes: (S.boxes || []).length,
            colors: { bspBuy: S.bspBuy, bspSell: S.bspSell, up: S.upColor, down: S.downColor, tagBg: S.tagBg },
            bspSeg: fmt(S.bspSeg), bspPen: fmt(S.bspPen)
          };
        },
        // 缠论算法侧读数（与正本 compute() 对表用）：计数 / 趋势 / 实际生效的算法参数
        chanInfo: function () {
          var c = DEFAULTS.main.chanlun;
          if (!c || !c.enabled || !lastKd) return null;
          var r = cachedChanlun(lastKd, c);
          return { bars: lastKd.length, counts: r.counts, trend: r.trend, algo: r.algo, cfg: JSON.parse(JSON.stringify(c)) };
        },
        vpLines: function () {
          var l = [];
          try { l = drawings ? (drawings.drawings() || []) : []; } catch (e) { return [{ err: String(e) }]; }
          var out = [];
          for (var i = 0; i < l.length; i++) {
            if (!l[i] || l[i].kind !== "fixed-range-volume-profile") continue;
            var v = _vpLinesFor(l[i]);
            out.push({ id: l[i].id, lines: v });
          }
          return out;
        },
        // 当前全部划线（调试用）
        ddList: function () {
          var l = [];
          try { l = drawings ? (drawings.drawings() || []) : []; } catch (e) { return []; }
          return l.map(function (d) { return { id: d.id, kind: d.kind, tool: d.__ddTool || null, pts: (d.points || []).length }; });
        },
        // 指定类型的划线点/坐标（调试用）
        ddPoints: function (kind) {
          var l = [];
          try { l = drawings ? (drawings.drawings() || []) : []; } catch (e) { return []; }
          var ts = chart ? chart.timeScale() : null;
          return l.filter(function (d) { return !kind || d.kind === kind; }).map(function (d) {
            return {
              id: d.id, kind: d.kind,
              pts: (d.points || []).map(function (p) { return { time: p.time, price: p.price, x: ts ? ts.timeToCoordinate(p.time) : null }; })
            };
          });
        },
        // 区间成交量的 vp 样式（调试/核对设置是否落到划线）
        vpStyles: function () {
          var l = [];
          try { l = drawings ? (drawings.drawings() || []) : []; } catch (e) { return []; }
          return l.filter(function (d) { return d && d.kind === "fixed-range-volume-profile"; })
            .map(function (d) { var v = (d.style && d.style.vp) || {}; return { id: d.id, rows: v.rows, vaVolume: v.vaVolume, boxColor: v.boxColor, percentWidth: v.percentWidth, placement: v.placement, upColor: v.upColor, poc: v.poc, vah: v.vah, val: v.val }; });
        },
        tip: function (i) { var kd = toKLineData(lastBars); if (i == null || !kd[i]) return null; renderTipForBar(kd[i], 300, 200); return $("kTip") ? $("kTip").style.display : null; },
        legendAt: function (i) { updateLegendAt(i); return $("kLegend") ? $("kLegend").textContent : null; },
        candleVisible: function () { return sCandle && sCandle.options ? sCandle.options().visible : null; },
        yellowVisible: function () { return sYellow && sYellow.options ? sYellow.options().visible : null; }
      };
    },
    // 2026-10-20 · 05 主题自适应探针：资源关键字段 + 主动重刷（供无头验收两主题对比）
    hqThemeProbe: function () {
      var R = (window.JSChart && window.JSChart.GetResource && window.JSChart.GetResource()) || null;
      if (!R) return null;
      return {
        theme: document.documentElement.getAttribute("data-theme"),
        isDark: (function () { try { return _isDarkTheme(); } catch (e) { return null; } })(),
        DefaultTextColor: R.DefaultTextColor,
        IndexTitleColor: R.IndexTitleColor,
        TitleNameColor: R.Title ? R.Title.NameColor : null,
        TitleVolColor: R.Title ? R.Title.VolColor : null,
        FrameSplitTextColor: R.FrameSplitTextColor,
        FrameSplitPen: R.FrameSplitPen,
        UpTextColor: R.UpTextColor,
        DownTextColor: R.DownTextColor,
        MinutePriceColor: R.Minute ? R.Minute.PriceColor : null,
        MinuteAvPriceColor: R.Minute ? R.Minute.AvPriceColor : null,
        CursorPen: R.CursorPen,
      };
    },
    hqApplyThemeResource: function () { return hqApplyThemeResource(); },
    hqThemeResource: function () { return !!hqThemeResource(); },
  };
})();
