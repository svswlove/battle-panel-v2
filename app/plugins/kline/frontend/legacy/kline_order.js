/* ============================================================================
 * engine/web/kline_order.js — 弹窗 K 线「分时下单」模块（2026-10-21 · 01）
 * ----------------------------------------------------------------------------
 * 需求（主人）：
 *   ① 分时图右键 → 下单菜单，自动带入光标所在 Y 轴价格；
 *   ② 点盘口挂单 → 直接开面板并填好价格（点卖档=买、点买档=卖，同花顺口径）；
 *   ③ 其他模式同样从右键进：条件单（止损/止盈/回落/反弹/突破/定时 + OCO 二选一）；
 *   ④ 纸面阶段，不碰实盘。
 *
 * 边界：
 *   · 本文件只做 UI 与取数编排；校验/撮合/记账全在 core/manual_orders.py，
 *     前端不做第二套规则（避免"前端放行、后端拒绝"的两套口径）。
 *   · 不修改 KLineApp 内部状态：只包 open/setPeriod/close 三个公开入口（与 kline_quote5.js 同法）。
 *   · 价格反解走 KLineApp.hqPriceAtY（HQChart 主图坐标，设备像素已换算）。
 *   · 提交后一切以服务端回报为准；失败原样显示，不乐观假设成交。
 * ==========================================================================*/
(function () {
  "use strict";

  var PANEL_ID = "koPanel";
  var st = {
    code: null, name: "", period: null, open: false, tab: "buy",
    quote: null, account: null, orders: [], conds: [],
    side: "buy", busy: false, msg: "", msgCls: "",
    timer: null, seq: 0,
    condType: "stop_loss",
    alerts: [],           // 本票价格预警（/api/p/alert/alert/list 缓存，右键菜单与图上预警线共用）
    metrics: null,        // {atr14, ma5}（服务端日线口径，条件单用）
    pricePick: null,      // 价格快捷选档（last/bid1/ask1/limit_up/limit_down）：选中后随行情实时刷新
    lock: false,          // 数量/金额锁（2026-10-21 主人）：锁住选定的数字，解锁才能改
    dragX: null, dragY: null
  };

  var COND_LABEL = {
    stop_loss: "止损卖出", take_profit: "止盈卖出", trailing_sell: "回落卖出",
    rebound_buy: "反弹买入", breakout_buy: "突破买入", time_order: "定时委托",
    breakeven_stop: "保本止损", ma5_break: "破五日线卖出", signal_buy: "信号买入"
  };
  var COND_HINT = {
    stop_loss: "现价跌到触发价 → 卖出",
    take_profit: "现价涨到触发价 → 卖出",
    trailing_sell: "自激活后最高价回落到幅度 → 卖出",
    rebound_buy: "自激活后最低价反弹到幅度 → 买入",
    breakout_buy: "现价涨到触发价 → 买入",
    time_order: "到点按设定方向委托",
    breakeven_stop: "浮盈达 1.5×ATR 后跌回成本 → 全部卖出（QMT 止损四层第①层）",
    ma5_break: "盘中破 MA5−0.3ATR 或 14:57 后破 MA5 → 卖出",
    signal_buy: "分钟 K 闭合命中信号 → 市价买入（同票当日有手工单则自动引擎让开）"
  };
  var STATUS_CN = {
    REPORTED: "挂单", PARTIAL: "部分成交", FILLED: "已成交",
    CANCELLED: "已撤", REJECTED: "已拒",
    ACTIVE: "监控中", TRIGGERED: "已触发", EXPIRED: "已过期", FAILED: "触发失败"
  };

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function num(v) {
    if (v === null || v === undefined || v === "") return null;   // Number(null)=0 会伪造价格/数量
    var n = Number(v);
    return isFinite(n) ? n : null;
  }
  function fmt(v, d) { var n = num(v); return n == null ? "—" : n.toFixed(d == null ? 2 : d); }
  function money(v) {
    var n = num(v); if (n == null) return "—";
    return n.toLocaleString("zh-CN", { maximumFractionDigits: 0 });
  }
  function clsOf(p, pre) {
    if (!num(p) || !num(pre)) return "";
    return Number(p) > Number(pre) ? "up" : (Number(p) < Number(pre) ? "down" : "");
  }

  // ---------------------------------------------------------------- 代码/周期跟踪
  function codeFromTitle() {
    var t = $("klineTitle");
    var m = (t && t.textContent || "").match(/(\d{6}\.(?:SH|SZ|BJ))/);
    return m ? m[1] : null;
  }
  function nameFromTitle() {
    var t = $("klineTitle");
    var s = (t && t.textContent || "").replace(/\s*\d{6}\.(?:SH|SZ|BJ).*$/, "").trim();
    return s || "";
  }
  function periodFromDom() {
    var on = document.querySelector("#klineModal button[data-period].on");
    if (on && on.dataset) return on.dataset.period;
    var pill = $("kMinPill");
    if (pill && pill.classList.contains("on")) return "m";
    return null;
  }
  function modalOpen() {
    var m = $("klineModal");
    return !!(m && m.style.display !== "none");
  }
  function syncFromDom() {
    if (!modalOpen()) { return; }
    var c = codeFromTitle();
    if (c && c !== st.code) {
      st.code = c; st.name = nameFromTitle();
      st.quote = null; st.orders = []; st.conds = [];
      if (st.open) loadContext();
    }
    var p = periodFromDom();
    if (p && p !== st.period) st.period = p;
  }

  // ---------------------------------------------------------------- 行情/账户
  function fetchJSON(url, opt) {
    return fetch(url, opt || { cache: "no-store" }).then(function (r) {
      return r.ok ? r.json() : r.json().then(function (j) { throw j; });
    });
  }
  function loadContext() {
    if (!st.code) return Promise.resolve();
    var my = ++st.seq;
    return Promise.all([
      fetchJSON("/api/quote5/" + encodeURIComponent(st.code)).catch(function () { return null; }),
      fetchJSON("/api/order/list").catch(function () { return null; })
    ]).then(function (arr) {
      if (my !== st.seq) return;
      st.quote = arr[0] || null;
      if (arr[1]) {
        st.account = arr[1].account || null;
        st.orders = arr[1].orders || [];
        st.conds = arr[1].conditions || [];
        st.metrics = (arr[1].metrics || {})[st.code] || null;
      }
      paintLive();
      syncChartLines();
    });
  }

  // ---------------------------------------------------------------- 右键菜单
  function closeMenu() {
    var m = $("koMenu");
    if (m) { m.hidden = true; m.innerHTML = ""; }
    var s = $("koSub");
    if (s) { s.hidden = true; s.innerHTML = ""; }
  }
  function placeAt(el, x, y) {
    el.style.left = "0px"; el.style.top = "0px";
    var r = el.getBoundingClientRect();
    var left = x, top = y;
    if (left + r.width > window.innerWidth - 8) left = Math.max(8, window.innerWidth - r.width - 8);
    if (top + r.height > window.innerHeight - 8) top = Math.max(8, window.innerHeight - r.height - 8);
    el.style.left = left + "px"; el.style.top = top + "px";
  }
  function menuHtml(price, outside) {
    var p = outside ? null : price;
    var pv = p == null ? "—" : fmt(p);
    var head = '<div class="ko-mh">' + esc(st.name || "") + " " + esc(st.code || "") +
      " · <b>" + pv + "</b></div>";
    // 2026-11-02 主人：加入自选要能选到具体分组 → 主项改为子菜单入口。
    //   不在池：列分组、点哪个加哪个；已在池：当前组打勾，点别的组=改组，底部给移出。
    var inW = (window.KLineApp && typeof KLineApp.isWatched === "function") ? KLineApp.isWatched(st.code) : false;
    var watch = '<div class="ko-mi" data-act="watchg"><span>' + (inW ? "自选分组" : "加入自选") + '</span><i>▸</i></div>';
    // 2026-11-13 主人：右键「加入选股」→ 放进当日日期分组（10 点后新建、超量清理）
    var watchSel = '<div class="ko-mi" data-act="watch_sel"><span>加入选股</span><i>★</i></div>';
    var cond = '<div class="ko-mi" data-act="cond"><span>条件单</span><i>▸</i></div>';
    // 价格预警（2026-11-04 主人）：只推不下单，与「条件单」分开摆，避免误点下单
    var alertM = '<div class="ko-mi" data-act="alert"><span>价格预警</span><i>▸</i></div>';
    var list = '<div class="ko-mi" data-act="list"><span>委托与条件单</span><i>' +
      (st.orders.length + st.conds.filter(function (c) { return c.status === "ACTIVE"; }).length) + '</i></div>';
    var sep = '<div class="ko-sep"></div>';
    var refresh = '<div class="ko-mi" data-act="refresh"><span>刷新行情</span><i>↻</i></div>';
    // 2026-10-30 主人：日线不要分时那套买卖为主——给「加入自选 / 条件单 / 主图设置」；分时保持买卖为主。
    if (st.period === "t") {
      return head + watch + watchSel +
        '<div class="ko-mi" data-act="buy"><span>买入</span><i>B</i></div>' +
        '<div class="ko-mi" data-act="sell"><span>卖出</span><i>S</i></div>' +
        sep + alertM + cond + list + sep +
        '<div class="ko-mi" data-act="mark"><span>分时标记</span><i>▸</i></div>' + refresh;
    }
    return head + watch + watchSel + alertM + cond +
      '<div class="ko-mi" data-act="main"><span>主图设置</span><i>▸</i></div>' +
      sep + list + sep + refresh;
  }

  // ---- 自选分组子菜单（2026-11-02 主人：加入自选要能选分组）----
  // 分组清单与每票所在组由 KLineApp 在拉成员集时一并缓存（/api/watchlist.json），菜单不再发请求。
  function watchGroupName(gid) {
    var gs = (window.KLineApp && KLineApp.watchGroups) ? KLineApp.watchGroups() : null;
    if (gs) for (var i = 0; i < gs.length; i++) if (gs[i].id === gid) return gs[i].name;
    return gid || "";
  }
  function watchMenuHtml() {
    var app = window.KLineApp || {};
    var gs = app.watchGroups ? app.watchGroups() : null;
    var inW = app.isWatched ? app.isWatched(st.code) : false;
    var cur = app.watchGroupOf ? app.watchGroupOf(st.code) : "";
    var h = '<div class="ko-mh"><b>' + (inW ? "自选分组" : "加入自选") + '</b> <i class="ko-dim">' +
      esc(inW && cur ? watchGroupName(cur) : (st.name || st.code || "")) + "</i></div>";
    if (!gs || !gs.length) {
      // 没拿到分组就不编选项（宁可不给点，也不默认落默认组）
      h += '<div class="ko-mi ko-dim"><span>分组加载中…</span></div>';
      return h;
    }
    gs.forEach(function (g) {
      // 2026-11-13 主人：已经在池里的票要有标识，并可通过点星星移出。
      //   ★ = 当前就在这一组（点它 = 移出自选）；☆ = 不在（点它 = 加进这一组）。
      var on = inW && cur === g.id;
      h += '<div class="ko-mi" data-act="watch_add" data-gid="' + esc(g.id) + '"><span>' + esc(g.name) +
        '</span><i class="ko-star' + (on ? " is-on" : "") + '" data-act="watch_star" data-gid="' + esc(g.id) +
        '" title="' + (on ? "点击移出自选池" : "点击加入该分组") + '">' + (on ? "★" : "☆") + "</i></div>";
    });
    if (inW) h += '<div class="ko-sep"></div><div class="ko-mi" data-act="watch_off"><span>移出自选</span><i>☆</i></div>';
    return h;
  }
  // 弹窗刚开、首个 watchlist 请求还没回 → 拉一次，到位后把已打开的这个子菜单补画上。
  // 2026-11-13：改为**每次打开菜单都强制重拉** —— 弹窗开很久时，期间新建的分组（如 1112）
  //   与别处加进池的票都不在旧缓存里，菜单会显示“加入自选”而票其实已在池内。
  function ensureWatchGroups() {
    var app = window.KLineApp || {};
    try {
      if (app.watchReload) app.watchReload();
      else if (!app.watchGroups || !app.watchGroups()) { if (app.watchLoad) app.watchLoad(); }
    } catch (e) {}
    var n = 0;
    var t = setInterval(function () {
      if (app.watchGroups && app.watchGroups()) {
        clearInterval(t);
        if (_subEl && !_subEl.hidden && _subEl.getAttribute("data-kind") === "watchg") {
          _subEl.innerHTML = watchMenuHtml();
        }
      } else if (++n > 12) { clearInterval(t); }   // ~2.4s 后不再等（接口异常也不空转）
    }, 200);
  }

  // 主图设置（2026-10-30 主人：筹码分布等从「工具」搬进来；默认根数任意填）
  var VB_KEY = "kline_visible_bars_v1";
  function visibleBars() {
    try {
      var v = parseInt(localStorage.getItem(VB_KEY), 10);
      if (isFinite(v) && v >= 5 && v <= 2000) return v;
    } catch (e) {}
    return 60;
  }
  function setVisibleBars(n) { try { localStorage.setItem(VB_KEY, String(n)); } catch (e) {} }
  function toolsOf() {
    if (window.KLineApp && typeof KLineApp.toolsState === "function") return KLineApp.toolsState();
    return { chips: false, adjust: true, cost: false, bs: true, tpsl: false, dn: false };
  }
  function mainMenuHtml() {
    var vb = visibleBars();
    var t = toolsOf();
    var tick = function (on) { return on ? "✓" : ""; };
    var row = function (act, label, on) {
      return '<div class="ko-mi" data-act="' + act + '"><span>' + label + '</span><i>' + tick(on) + '</i></div>';
    };
    return '<div class="ko-mh"><b>主图设置</b> <i class="ko-dim">默认显示 ' + vb + ' 根</i></div>' +
      '<div class="ko-mi" data-act="vb" data-v="60"><span>60 根</span><i>' + tick(vb === 60) + '</i></div>' +
      '<div class="ko-mi" data-act="vb" data-v="120"><span>120 根</span><i>' + tick(vb === 120) + '</i></div>' +
      '<div class="ko-mi" data-act="vb" data-v="240"><span>240 根</span><i>' + tick(vb === 240) + '</i></div>' +
      '<div class="ko-mi" data-act="vb_custom"><span>自定义根数…</span><i class="ko-dim">' + vb + '</i></div>' +
      '<div class="ko-sep"></div>' +
      row("tools_chips", "筹码分布", t.chips) +
      row("tools_adjust", "复权事件", t.adjust) +
      row("tools_cost", "成本线", t.cost) +
      row("tools_bs", "买卖点", t.bs) +
      row("tools_tpsl", "止盈止损线", t.tpsl) +
      '<div class="ko-sep"></div>' +
      row("tools_dn", "动能K染色", t.dn);   // 2026-11-02：主图叠加动能K染色（默认关）
  }
  function markMenuHtml() {
    var m = marks();
    var row = function (k, label) {
      return '<div class="ko-mi" data-act="mk_' + k + '"><span>' + label + '</span><i>' + (m[k] ? "✓" : "") + '</i></div>';
    };
    return '<div class="ko-mh"><b>分时标记</b></div>' +
      row("bs", "买卖点") + row("cost", "持仓成本线") + row("order", "委托线") + row("cond", "条件单线") +
      '<div class="ko-sep"></div>' +
      '<div class="ko-mi" data-act="mk_off"><span>全部关闭</span></div>';
  }
  function condMenuHtml(price) {
    var p = price == null ? "" : fmt(price);
    var h = '<div class="ko-mh"><b>条件单</b> · 触发价 ' + (p || "手动填") + "</div>";
    Object.keys(COND_LABEL).forEach(function (k) {
      h += '<div class="ko-mi" data-act="ctype" data-type="' + k + '"><span>' + COND_LABEL[k] +
        '</span><i class="ko-dim">' + COND_HINT[k] + "</i></div>";
    });
    return h;
  }

  // ---------------------------------------------------------------- 价格预警（2026-11-04 主人）
  // 「有票要手动下单时不用再找夏天」：右键 Y 轴价 → 设「跌到/涨到该价提醒」，只推主人 QQ，**不下单**。
  // 2026-11-12 修：预警页重建后旧根路径 `/api/alert/*` 已废（8810 返回 404/405），右键点了没反应。
  // 现统一打插件唯一端点 `/api/p/alert/alert/{list,write}`（背后仍是 alert_store 唯一写入口），
  // 来源固定 kline → 后端按 source 归到 origin=manual（主人手设，正常推送）。
  // 均线类一律 dynamic（后端强制校验），避免「阈值随交易日漂移」——图上只画价格类预警线。
  var ALERT_LINE = "#ff7a45";
  //: 本菜单能建的四类（含均线动态线）；别的类型（跌幅%、回踩）不列不画，以免把阀值当成价格画出一条错线
  var MENU_ALERT_KINDS = { PRICE_BELOW: 1, PRICE_ABOVE: 1, LINE_BELOW: 1, MA_BELOW: 1 };
  // 2026-11-12 主人：条目太多，收成两组（白黄线 / 移动均线），点进去再选具体那条。
  //   二级不用悬停展开，只用点击下钻——悬停换内容容易误点到刚换上来的那一行。
  function alertMenuHtml(price) {
    var p = (price == null || !(price > 0)) ? priceNow() : price;
    var pv = p == null ? "—" : fmt(p);
    var h = '<div class="ko-mh"><b>价格预警</b> · 触发价 ' + pv + "</div>";
    h += '<div class="ko-mi" data-act="alert_add" data-type="PRICE_BELOW" data-price="' + (p == null ? "" : p) + '">' +
      '<span>跌破 ' + pv + '</span><i class="ko-dim">跌到该价提醒</i></div>';
    h += '<div class="ko-mi" data-act="alert_add" data-type="PRICE_ABOVE" data-price="' + (p == null ? "" : p) + '">' +
      '<span>突破 ' + pv + '</span><i class="ko-dim">涨到该价提醒</i></div>';
    h += '<div class="ko-sep"></div>';
    h += '<div class="ko-mi" data-act="alert_grp" data-grp="line"><span>白黄线</span><i>▸</i></div>';
    h += '<div class="ko-mi" data-act="alert_grp" data-grp="ma"><span>移动均线</span><i>▸</i></div>';
    h += '<div class="ko-sep"></div>';
    h += '<div class="ko-mi" data-act="alert_list"><span>本票预警</span><i>' + (st.alerts || []).length + "</i></div>";
    return h;
  }
  function alertGroupHtml(grp) {
    var h = '<div class="ko-mi" data-act="alert_back"><span>‹ 返回</span><i class="ko-dim">价格预警</i></div>';
    if (grp === "line") {
      h += '<div class="ko-mh"><b>白黄线</b></div>';
      h += '<div class="ko-mi" data-act="alert_add" data-type="LINE_BELOW" data-line="white">' +
        '<span>跌破白线</span><i class="ko-dim">动态</i></div>';
      h += '<div class="ko-mi" data-act="alert_add" data-type="LINE_BELOW" data-line="yellow">' +
        '<span>跌破黄线</span><i class="ko-dim">动态</i></div>';
      return h;
    }
    h += '<div class="ko-mh"><b>移动均线</b></div>';
    [["ma5", "5日线"], ["ma10", "10日线"], ["ma20", "20日线"], ["ma60", "60日线"]].forEach(function (m) {
      h += '<div class="ko-mi" data-act="alert_add" data-type="MA_BELOW" data-ma="' + m[0] + '">' +
        '<span>跌破 ' + m[1] + '</span><i class="ko-dim">动态</i></div>';
    });
    return h;
  }
  function alertListHtml() {
    var arr = st.alerts || [];
    var h = '<div class="ko-mh"><b>本票预警</b> <i class="ko-dim">' + esc(st.code || "") + "</i></div>";
    if (!arr.length) return h + '<div class="ko-mi ko-dim"><span>未设预警</span></div>';
    arr.forEach(function (a) {
      var desc = a.kind === "line"
        ? ("跌破" + (a.tag || (a.line === "yellow" ? "黄线" : (a.line === "white" ? "白线" : a.line))) + "（动态）")
        : ((a.op === ">" ? "突破 " : "跌破 ") + fmt(a.price));
      h += '<div class="ko-mi" data-act="alert_del" data-dp="' + esc(a.dp_id) + '">' +
        '<span>' + esc(desc) + '</span><i class="ko-dim">' + (a.enabled ? "删" : "已停") + "</i></div>";
    });
    return h;
  }
  function loadAlerts() {
    if (!st.code) return Promise.resolve();
    return fetchJSON("/api/p/alert/alert/list")
      .then(function (j) {
        st.alerts = ((j && j.plans) || [])
          .filter(function (p) { return p && p.code === st.code && MENU_ALERT_KINDS[p.kind]; })
          .map(function (p) {
            var isLine = p.kind === "LINE_BELOW" || p.kind === "MA_BELOW";
            return {
              dp_id: p.dp_id,
              kind: isLine ? "line" : "price",
              line: p.line || (p.kind === "MA_BELOW" ? "ma5" : "white"),
              tag: p.level_tag || "",
              op: p.op || "<",
              price: isLine ? null : Number(p.value),
              enabled: p.enabled !== false,
              origin: p.origin,
              notify: p.notify,
            };
          });
        syncChartLines();
        var s = $("koSub");
        if (s && !s.hidden && s.getAttribute("data-kind") === "alertl") s.innerHTML = alertListHtml();
      })
      .catch(function () { st.alerts = []; });
  }
  function alertAdd(it) {
    var type = it.getAttribute("data-type");
    var line = it.getAttribute("data-line") || "white";
    var ma = it.getAttribute("data-ma") || "ma5";
    var price = num(it.getAttribute("data-price"));
    if ((type === "PRICE_BELOW" || type === "PRICE_ABOVE") && !(price > 0)) {
      toast("请先在图上点一个有效价格", "bad"); return;
    }
    var body = { action: "add", code: st.code, name: st.name || "", type: type,
                 source: "kline", window: "09:35-14:55" };
    if (type === "LINE_BELOW") { body.line = line; body.dynamic = true; }
    else if (type === "MA_BELOW") { body.ma = ma; body.dynamic = true; }
    else { body.value = price; }
    fetchJSON("/api/p/alert/alert/write", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (j) {
      if (!j || !j.ok) { toast("设预警失败：" + ((j && j.error) || "未知"), "bad"); return; }
      if (j.duplicate) { toast("该预警已存在", "warn"); }
      else { toast("已设预警：" + ((j.entry && j.entry.theme) || type), "ok"); }
      (j.warnings || []).forEach(function (w) { toast(w, "warn"); });
      loadAlerts();
    }).catch(function (err) {
      toast("设预警失败：" + (err && err.message ? err.message : err), "bad");
    });
  }
  function alertDel(it) {
    var dp = it.getAttribute("data-dp");
    if (!dp) return;
    fetchJSON("/api/p/alert/alert/write", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "remove", dp_id: dp })
    }).then(function (j) {
      if (!j || !j.ok) { toast("删预警失败：" + ((j && j.error) || "未知"), "bad"); return; }
      toast("已删预警", "ok");
      loadAlerts();
    }).catch(function (err) { toast("删预警失败：" + (err && err.message ? err.message : err), "bad"); });
  }
  function marks() {
    var d = { bs: true, cost: true, order: true, cond: true };
    try {
      var s = JSON.parse(localStorage.getItem("ko_marks") || "null");
      if (s && typeof s === "object") for (var k in d) if (k in s) d[k] = !!s[k];
    } catch (e) {}
    return d;
  }
  function saveMarks(m) { try { localStorage.setItem("ko_marks", JSON.stringify(m)); } catch (e) {} }
  function syncChartLines() {
    var app = window.KLineApp;
    if (!app || typeof app.setExtraLines !== "function") return;
    var m = marks();
    var lines = [];
    if (m.cost) {
      var pos = posOf(st.code);
      var c = pos ? num(pos.cost_price) : null;
      if (c) lines.push({ price: c, color: "#ffd166", label: "成本 " + c.toFixed(2) });
    }
    if (m.order) {
      (st.orders || []).forEach(function (o) {
        if (o.ts_code !== st.code) return;
        if (o.status !== "REPORTED" && o.status !== "PARTIAL") return;
        var p = num(o.limit_price);
        if (p) lines.push({ price: p, color: "#4da3ff", label: (o.side === "BUY" ? "买" : "卖") + " " + p.toFixed(2) + "×" + (o.qty || "") });
      });
    }
    if (m.cond) {
      (st.conds || []).forEach(function (o) {
        if (o.code !== st.code || o.status !== "ACTIVE") return;
        var p = o.trigger && num(o.trigger.price);
        if (p) lines.push({ price: p, color: "#9aa4b2", label: (o.label || "条件") + " " + p.toFixed(2) });
      });
    }
    // 价格预警线（2026-11-04）：只画价格类；均线类是动态值，图上不硬画（防画错一条线误导）
    // 2026-11-12 主人：默认**不画线**，只在右侧价标留一个小标记，点标记才展开那条线（kind=alert 交给 kline_lc）
    (st.alerts || []).forEach(function (a) {
      if (a.kind !== "price" || !(a.price > 0)) return;
      lines.push({ price: Number(a.price), color: ALERT_LINE, kind: "alert", dp_id: a.dp_id,
                   label: "预警 " + Number(a.price).toFixed(2) });
    });
    app.setExtraLines(lines);
  }

  // ---------------- 叠加对比（2026-10-21 主人）----------------
  function _pctFromIntraday(j) {
    var pts = (j && j.points) || [];
    var prev = Number(j && j.prev_close) || 0;
    if (!(prev > 0) || !pts.length) return null;
    return pts.map(function (p) {
      var c = Number(p.close);
      return (c > 0) ? (c / prev - 1) * 100 : null;
    });
  }
  // ---------------- 叠加自定义品种：模糊搜索（2026-11-03 主人标注 61）----------------
  //   原来只能 prompt 手输代码（如 600519.SH），改不了简称；现在输入代码或名称任意子串，
  //   走 `/api/watchlist/search`（个股 + 板块同接口），点结果即叠加。Esc 关闭。
  function openOvPicker() {
    var b = ensureOvPicker();
    var m = $("koMenu");
    var r = (m && !m.hidden) ? m.getBoundingClientRect() : null;
    b.hidden = false;
    placeAt(b, r ? r.left : Math.round(window.innerWidth / 2 - 135), r ? r.top : 120);
    var inp = b.querySelector("#koOvQ");
    inp.value = "";
    scheduleOvSearch("");
    setTimeout(function () { try { inp.focus(); } catch (e) {} }, 0);
    if (!_ovpBound) {
      _ovpBound = true;
      document.addEventListener("mousedown", function (e) {
        if (!_ovpEl || _ovpEl.hidden) return;
        if (_ovpEl.contains(e.target)) return;
        closeOvPicker();
      }, true);
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && _ovpEl && !_ovpEl.hidden) closeOvPicker();
      }, true);
    }
  }


  var _subEl = null, _subTimer = null;
  function ensureSub() {
    if (_subEl && _subEl.parentNode) return _subEl;
    _subEl = document.createElement("div");
    _subEl.id = "koSub"; _subEl.className = "ko-menu"; _subEl.hidden = true;
    _subEl.style.zIndex = "122";
    _subEl.onclick = function (e) { onMenuAction(e, _subEl); };
    _subEl.onmouseenter = function () { if (_subTimer) { clearTimeout(_subTimer); _subTimer = null; } };
    _subEl.onmouseleave = function () { scheduleSubClose(); };
    document.body.appendChild(_subEl);
    return _subEl;
  }
  function openSub(anchor, html, kind) {
    var s = ensureSub();
    s.innerHTML = html; s.hidden = false;
    s.setAttribute("data-kind", kind || "");   // 异步数据到达后只补画仍打开的那一类子菜单
    var r = anchor.getBoundingClientRect();
    s.style.left = Math.min(r.right - 4, window.innerWidth - 218) + "px";
    s.style.top = r.top + "px";
    var h = s.offsetHeight || 200;
    if (r.top + h > window.innerHeight - 8) s.style.top = Math.max(8, window.innerHeight - h - 8) + "px";
  }
  function closeSub() { if (_subEl) _subEl.hidden = true; }
  function scheduleSubClose() {
    if (_subTimer) clearTimeout(_subTimer);
    _subTimer = setTimeout(closeSub, 220);
  }

  function openMenu(ev, price, outside) {
    var m = $("koMenu");
    if (!m) {
      m = document.createElement("div");
      m.id = "koMenu"; m.className = "ko-menu"; m.hidden = true;
      document.body.appendChild(m);
    }
    closeSub();
    st._menuPrice = price; st._menuOutside = outside;
    loadAlerts();          // 右键即刷新本票预警（≤ 一次轻请求），供子菜单计数与图上预警线
    m.innerHTML = menuHtml(price, outside);
    m.hidden = false;
    placeAt(m, ev.clientX, ev.clientY);
    m.onclick = function (e) { onMenuAction(e, m); };
    // 2026-10-21 主人：悬停即展开子项，不用点
    m.onmouseover = function (e) {
      var it = e.target.closest("[data-act]");
      if (!it) return;
      var act = it.getAttribute("data-act");
      if (act === "overlay") { /* 叠加已移除 */ }
      else if (act === "mark") openSub(it, markMenuHtml(), "mark");
      else if (act === "cond") openSub(it, condMenuHtml(st._menuPrice), "cond");
      else if (act === "alert") openSub(it, alertMenuHtml(st._menuPrice), "alert");
      else if (act === "main") openSub(it, mainMenuHtml(), "main");
      else if (act === "watchg") { openSub(it, watchMenuHtml(), "watchg"); ensureWatchGroups(); }
      else scheduleSubClose();
    };
    m.onmouseleave = scheduleSubClose;
    syncPendRow();
  }

  function onMenuAction(e, src) {
    var it = e.target.closest("[data-act]");
    if (!it) return;
    var act = it.getAttribute("data-act");
    if (act === "buy" || act === "sell") { e.stopPropagation(); closeMenu(); openPanel(act); }
    else if (act === "watch") {
      e.stopPropagation(); closeMenu();
      if (window.KLineApp && typeof KLineApp.toggleWatch === "function") KLineApp.toggleWatch();
    }
    else if (act === "cond") { e.stopPropagation(); openSub(it, condMenuHtml(st._menuPrice), "cond"); }
    else if (act === "alert") { e.stopPropagation(); openSub(it, alertMenuHtml(st._menuPrice), "alert"); }
    else if (act === "alert_grp") {
      e.stopPropagation();
      if (_subEl) _subEl.innerHTML = alertGroupHtml(it.getAttribute("data-grp"));   // 原地下钻，不另开层
    }
    else if (act === "alert_back") {
      e.stopPropagation();
      if (_subEl) _subEl.innerHTML = alertMenuHtml(st._menuPrice);
    }
    else if (act === "alert_add") { e.stopPropagation(); closeMenu(); alertAdd(it); }
    else if (act === "alert_list") { e.stopPropagation(); openSub(it, alertListHtml(), "alertl"); }
    else if (act === "alert_del") { e.stopPropagation(); alertDel(it); }
    else if (act === "main") { e.stopPropagation(); openSub(it, mainMenuHtml(), "main"); }
    // 2026-11-02 主人：加入自选指定分组（已在池内则改组）
    else if (act === "watchg") { e.stopPropagation(); openSub(it, watchMenuHtml(), "watchg"); ensureWatchGroups(); }
    else if (act === "watch_add") {
      e.stopPropagation(); closeMenu();
      var gid = it.getAttribute("data-gid") || "";
      var appW = window.KLineApp;
      if (!appW || typeof appW.watchAddTo !== "function") { toast("自选功能未就绪", "bad"); return; }
      appW.watchAddTo(st.code, st.name || "", gid).then(function () {
        toast("已加入「" + watchGroupName(gid) + "」", "ok");
      }).catch(function (err) { toast("加入自选失败：" + (err && err.message ? err.message : err), "bad"); });
    }
    else if (act === "watch_off") {
      e.stopPropagation(); closeMenu();
      if (window.KLineApp && typeof KLineApp.toggleWatch === "function") KLineApp.toggleWatch();
    }
    // 2026-11-13 主人：加入选股 → 当日日期分组（后端算组名 + 超量清理）
    else if (act === "watch_sel") {
      e.stopPropagation(); closeMenu();
      fetch("/api/watchlist/add", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: "stock", code: st.code, name: st.name || "", autoMmdd: true }) })
        .then(function (r) {
          return r.json().then(function (j) {
            if (!r.ok) throw new Error((j && j.detail) || ("HTTP " + r.status));
            return j;
          });
        })
        .then(function (j) {
          if (window.KLineApp && KLineApp.watchReload) KLineApp.watchReload();
          var gname = j.group_name || (j.group || "");
          var msg = "已加入选股「" + gname + "」";
          if (j.created_group) msg += "（新建分组）";
          if (j.pruned && j.pruned.length) msg += "；清理旧分组：" + j.pruned.join("、");
          toast(msg, "ok");
          try { if (window.onWatchlistChanged) window.onWatchlistChanged(); } catch (e2) {}
        })
        .catch(function (err) { toast("加入选股失败：" + (err && err.message ? err.message : err), "bad"); });
    }
    // 2026-11-13 主人：点星星 —— 已在该组 = 移出，不在该组 = 加进去
    else if (act === "watch_star") {
      e.stopPropagation();
      var gidSt = it.getAttribute("data-gid") || "";
      var appSt = window.KLineApp || {};
      var onSt = !!(appSt.watchGroupOf && appSt.watchGroupOf(st.code) === gidSt);
      closeMenu();
      if (onSt) {
        fetch("/api/watchlist/remove", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ code: st.code }) })
          .then(function (r) { return r.json(); })
          .then(function () {
            if (appSt.watchReload) appSt.watchReload();
            toast("已移出自选", "ok");
            try { if (window.onWatchlistChanged) window.onWatchlistChanged(); } catch (e2) {}
          })
          .catch(function (err) { toast("移出失败：" + (err && err.message ? err.message : err), "bad"); });
      } else {
        if (!appSt.watchAddTo) { toast("自选功能未就绪", "bad"); return; }
        appSt.watchAddTo(st.code, st.name || "", gidSt).then(function () {
          toast("已加入「" + watchGroupName(gidSt) + "」", "ok");
        }).catch(function (err) { toast("加入自选失败：" + (err && err.message ? err.message : err), "bad"); });
      }
    }
    else if (act === "vb") {
      e.stopPropagation();
      var vbN = parseInt(it.getAttribute("data-v"), 10);
      if (isFinite(vbN) && vbN >= 5 && vbN <= 2000) {
        setVisibleBars(vbN);
        if (_subEl) _subEl.innerHTML = mainMenuHtml();
      }
    }
    else if (act === "vb_custom") {
      e.stopPropagation();
      var curVb = visibleBars();
      var raw = window.prompt("默认显示多少根 K 线？（5 ~ 2000）", String(curVb));
      if (raw != null) {
        var n = parseInt(String(raw).replace(/[^\d]/g, ""), 10);
        if (isFinite(n) && n >= 5 && n <= 2000) {
          setVisibleBars(n);
          if (_subEl) _subEl.innerHTML = mainMenuHtml();
        } else {
          window.alert("请输入 5 ~ 2000 之间的整数");
        }
      }
    }
    else if (act.indexOf("tools_") === 0) {
      e.stopPropagation();
      if (!window.KLineApp || typeof KLineApp.setTools !== "function") return;
      var tk = act.slice(6);
      var tc = toolsOf();
      var nt = { chips: !!tc.chips, adjust: tc.adjust !== false, cost: !!tc.cost, bs: tc.bs !== false, tpsl: !!tc.tpsl, dn: !!tc.dn };
      if (!(tk in nt)) return;
      nt[tk] = !nt[tk];
      KLineApp.setTools(nt);
      if (_subEl) _subEl.innerHTML = mainMenuHtml();   // 悬停面板原地刷新打勾
    }
    else if (act === "overlay") { e.stopPropagation(); }
    else if (act === "mark") { e.stopPropagation(); openSub(it, markMenuHtml()); }
    else if (act.indexOf("mk_") === 0) {
      e.stopPropagation();
      var k = act.slice(3);
      var mm = marks();
      if (k === "off") { mm.bs = false; mm.cost = false; mm.order = false; mm.cond = false; }
      else if (k in mm) { mm[k] = !mm[k]; }
      saveMarks(mm);
      if ((k === "bs" || k === "off") && window.KLineApp && typeof KLineApp.setBS === "function") {
        KLineApp.setBS(mm.bs);
      }
      if ((k === "cost" || k === "off") && window.KLineApp && typeof KLineApp.setCostVisible === "function") {
        KLineApp.setCostVisible(mm.cost);
      }
      if ((k === "cond" || k === "off") && window.KLineApp && typeof KLineApp.setTpslVisible === "function") {
        KLineApp.setTpslVisible(mm.cond);
      }
      loadContext().then(syncChartLines);
      if (_subEl) _subEl.innerHTML = markMenuHtml();   // 悬停面板原地刷新打勾
    }
    else if (act === "ov_clear") { /* removed */ }
    else if (act === "ov_sector") { /* removed */ }
    else if (act === "ov_index") { /* removed */ }
    else if (act === "ov_custom") { /* removed */ }
    else if (act === "ctype") {
      e.stopPropagation(); closeMenu();
      openPanel("cond", st._menuPrice, it.getAttribute("data-type"));
    } else if (act === "list") { e.stopPropagation(); closeMenu(); openPanel("list"); }
    else if (act === "cancelall") { e.stopPropagation(); closeMenu(); cancelAll(); }
    else if (act === "refresh") { e.stopPropagation(); closeMenu(); st.tab = st.tab; loadContext(); toast("已刷新"); }
  }


  // ---------------------------------------------------------------- 面板
  function ensurePanel() {
    var p = $(PANEL_ID);
    if (p) return p;
    p = document.createElement("div");
    p.id = PANEL_ID; p.className = "ko-panel"; p.hidden = true;
    document.body.appendChild(p);
    p.addEventListener("click", onPanelClick);
    p.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.stopPropagation(); closePanel(); }
      if (e.key === "Enter" && e.target && e.target.tagName === "INPUT") { e.preventDefault(); submit(); }
    });
    // 拖拽：按住标题栏（✕ 除外）可把卡片拖到任意位置（2026-10-21 主人）
    // 2026-10-21 二轮：监听挂 window，拖出窗口/失焦也能收尾，不会半截卡在拖拽态
    p.addEventListener("pointerdown", function (e) {
      var hd = e.target.closest(".ko-hd");
      if (!hd || e.button !== 0 || e.target.closest("button")) return;
      var r0 = p.getBoundingClientRect();
      var offX = e.clientX - r0.left, offY = e.clientY - r0.top;
      var sx = e.clientX, sy = e.clientY, moved = false;
      var mv = function (ev) {
        if (!moved && (Math.abs(ev.clientX - sx) > 4 || Math.abs(ev.clientY - sy) > 4)) moved = true;
        var x = Math.min(Math.max(0, ev.clientX - offX), Math.max(0, window.innerWidth - r0.width));
        var y = Math.min(Math.max(0, ev.clientY - offY), Math.max(0, window.innerHeight - 40));
        p.style.left = x + "px"; p.style.top = y + "px";
      };
      var up = function () {
        window.removeEventListener("pointermove", mv);
        window.removeEventListener("pointerup", up);
        window.removeEventListener("pointercancel", up);
        window.removeEventListener("blur", up);
        if (moved) window.__koDragAt = Date.now();   // 拖过就不把随后的 click 当点击
      };
      window.addEventListener("pointermove", mv);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", up);
      window.addEventListener("blur", up);
      e.preventDefault();
    });
    return p;
  }

  function quoteReady() { return !!(st.quote && num(st.quote.last)); }
  function priceNow() {
    return quoteReady() ? Number(st.quote.last) : null;
  }
  function availCash() {
    if (st.account) {
      var c = num(st.account.available_cash);
      if (c != null) return c;
    }
    return 0;
  }
  function totalAsset() { return st.account ? (num(st.account.total_asset) || 0) : 0; }
  function posOf(code) {
    var ps = (st.account && st.account.positions) || {};
    return ps[code] || null;
  }
  function availQty(code) {
    var p = posOf(code);
    if (!p) return 0;
    var a = num(p.available_qty);
    return a == null ? (num(p.qty) || 0) : a;
  }
  function posQty(code) {
    var p = posOf(code);
    return p ? (num(p.qty) || 0) : 0;
  }

  function tabBtn(key, label) {
    return '<button class="ko-tab' + (st.tab === key ? " on" : "") + '" data-tab="' + key + '">' + label + "</button>";
  }
  function shellHtml() {
    var q = st.quote || {};
    var title = st.name || st.code || "";
    return '<div class="ko-hd"><span class="ko-tt">' + esc(title) + "</span>" +
      '<span class="ko-code">' + esc(st.code || "") + "</span>" +
      '<span class="ko-mode">纸面</span>' +
      '<button class="ko-x" data-act="close" aria-label="关闭">✕</button></div>' +
      '<div class="ko-tabs">' + tabBtn("buy", "买入") + tabBtn("sell", "卖出") +
      tabBtn("cond", "条件单") + tabBtn("list", "记录") + "</div>" +
      '<div class="ko-body" id="koBody"></div>' +
      '<div class="ko-foot"><span id="koMsg" class="' + (st.msgCls || "") + '">' + esc(st.msg || "") + "</span>" +
      '<span class="ko-px">' + (q.last != null ? fmt(q.last) : "—") +
      " <i>" + (q.change_pct != null ? ((q.change_pct > 0 ? "+" : "") + fmt(q.change_pct) + "%") : "—") + "</i></span></div>";
  }

  // 数量/金额输入模式（2026-10-21 主人）：按钮切换 + localStorage 记住，下次打开沿用
  function qtyMode() {
    if (st.qtyMode) return st.qtyMode;
    try { st.qtyMode = localStorage.getItem("ko_qty_mode") || "qty"; } catch (e) { st.qtyMode = "qty"; }
    return st.qtyMode === "amt" ? "amt" : "qty";
  }
  function setQtyMode(m) {
    st.qtyMode = m === "amt" ? "amt" : "qty";
    try { localStorage.setItem("ko_qty_mode", st.qtyMode); } catch (e) {}
  }
  function lastAmount() {
    var v = 0;
    try { v = Number(localStorage.getItem("ko_amount_last")) || 0; } catch (e) { v = 0; }
    return v >= 1000 ? v : 10000;   // 过小的历史值（如锁定时误存 100）不沿用
  }
  function saveAmount(v) {
    if (!(v > 0)) return;
    try { localStorage.setItem("ko_amount_last", String(Math.round(v))); } catch (e) {}
  }
  // ---- 数量/金额锁（2026-10-21 主人）：小锁按钮，锁住即不可改，解锁才能改 ----
  function loadLock() {
    try { st.lock = localStorage.getItem("ko_lock") === "1"; } catch (e) { st.lock = false; }
    return st.lock;
  }
  function saveLock(v) {
    st.lock = !!v;
    try { localStorage.setItem("ko_lock", st.lock ? "1" : "0"); } catch (e) {}
  }
  function lastQty() {
    var v = 0;
    try { v = Number(localStorage.getItem("ko_qty_last")) || 0; } catch (e) { v = 0; }
    return v > 0 ? Math.floor(v) : 0;
  }
  function saveQty(v) {
    if (!(v > 0)) return;
    try { localStorage.setItem("ko_qty_last", String(Math.floor(v))); } catch (e) {}
  }
  // 价格快捷档：同一张表给「点击填入」和「实时刷新」两处用
  function levelPrice(f) {
    var q = st.quote || {};
    var map = {
      last: q.last,
      bid1: q.bids && q.bids[0] ? q.bids[0].price : null,
      ask1: q.asks && q.asks[0] ? q.asks[0].price : null,
      limit_up: q.limit_up,
      limit_down: q.limit_down
    };
    var v = num(map[f]);
    return v == null ? null : v;
  }
  var LOCK_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path d="M8 10V7a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><rect x="4.5" y="10" width="15" height="10.5" rx="2.6" fill="currentColor"/></svg>';
  var UNLOCK_SVG = '<svg viewBox="0 0 24 24" width="12" height="12" aria-hidden="true"><path d="M12 10V7a4 4 0 0 1 7 1.2" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><rect x="4.5" y="10" width="15" height="10.5" rx="2.6" fill="currentColor"/></svg>';

  function chipOn(f) { return st.pricePick === f ? " on" : ""; }
  function clearPick() {
    if (!st.pricePick) return;
    st.pricePick = null;
    var box = document.querySelector("#" + PANEL_ID + " .ko-chips");
    if (box) Array.prototype.forEach.call(box.querySelectorAll("button"), function (b) { b.classList.remove("on"); });
  }
  // 条件单预览线：图表上画一条灰色虚线，随触发价输入实时移动
  function syncCondPreview() {
    var app = window.KLineApp;
    if (!app) return;
    if (!st.open || st.tab !== "cond") {
      if (typeof app.clearCondPreview === "function") app.clearCondPreview();
      return;
    }
    var trig = num(($("koCTrig") || {}).value);
    if (trig == null) { if (typeof app.clearCondPreview === "function") app.clearCondPreview(); return; }
    if (typeof app.setCondPreview === "function") app.setCondPreview(trig);
  }

  function orderBodyHtml(side) {
    var q = st.quote || {};
    var isBuy = side === "buy";
    var pos = posOf(st.code);
    var px = priceNow();
    var mode = qtyMode();
    // 默认数量给一手（100 股）：不给「全部可买」做默认，避免一键把仓位打满的误操作；
    // 要满仓有「全部」快捷按钮。金额模式默认 1 万元（记住上次）。
    var qty = isBuy ? 100 : Math.min(100, availQty(st.code));
    if (isBuy && px && availCash() < px * 100) qty = 0;
    var useAmt = isBuy && mode === "amt";
    var amtVal = lastAmount();
    var locked = isBuy && loadLock();   // 锁只对买入页的数量/金额生效，卖出页永远可改
    if (locked) {
      // 锁定：数量/金额取上次锁定的值，不看默认值
      if (useAmt) amtVal = lastAmount();
      else if (lastQty() > 0) qty = lastQty();
    }
    var amt = px ? px * (useAmt ? clampLot(amtVal / px) : qty) : 0;
    var pct = totalAsset() ? (amt / totalAsset() * 100) : 0;
    var val = useAmt ? amtVal : qty;
    var unit = useAmt ? "元" : "股";
    var label = useAmt ? "金额" : "数量";
    return '<div class="ko-line"><span>可用 <b>¥' + money(availCash()) + "</b>" +
      (num(st.account && st.account.frozen_cash) > 0 ? ' <i class="ko-frz">冻 ¥' + money(st.account.frozen_cash) + "</i>" : "") +
      "</span>" +
      "<span>涨停 <b class=\"up\">" + fmt(q.limit_up) + "</b> 跌停 <b class=\"down\">" + fmt(q.limit_down) + "</b></span></div>" +
      '<div class="ko-row"><label>价格</label><div class="ko-inp"><input id="koPrice" type="number" step="0.01" value="' +
      (px ? fmt(px) : "") + '"><span>元</span></div>' +
      '<button class="ko-step" data-act="step" data-d="-0.01">−</button>' +
      '<button class="ko-step" data-act="step" data-d="0.01">+</button></div>' +
      '<div class="ko-chips"><button class="' + (st.pricePick === "last" ? "on" : "") + '" data-act="fill" data-f="last">最新</button>' +
      '<button class="' + (st.pricePick === "bid1" ? "on" : "") + '" data-act="fill" data-f="bid1">买一</button>' +
      '<button class="' + (st.pricePick === "ask1" ? "on" : "") + '" data-act="fill" data-f="ask1">卖一</button>' +
      '<button class="' + (st.pricePick === "limit_up" ? "on" : "") + '" data-act="fill" data-f="limit_up">涨停</button>' +
      '<button class="' + (st.pricePick === "limit_down" ? "on" : "") + '" data-act="fill" data-f="limit_down">跌停</button></div>' +
      (isBuy ? '<div class="ko-row2"><span class="ko-lb">输入</span><span class="ko-seg' + (locked ? " ko-dis" : "") + '" id="koQtyMode">' +
        '<button class="' + (!useAmt ? "on" : "") + '" data-act="qmode" data-v="qty">按数量</button>' +
        '<button class="' + (useAmt ? "on" : "") + '" data-act="qmode" data-v="amt">按金额</button>' +
        '</span><button class="ko-lock' + (locked ? " on" : "") + '" data-act="lock" title="' +
        (locked ? "已锁定：数量/金额不可改" : "未锁：可自由改数量/金额") + '">' + (locked ? LOCK_SVG : UNLOCK_SVG) + "</button></div>" : "") +
      '<div class="ko-row"><label>' + label + '</label><div class="ko-inp' + (locked ? " ko-lockin" : "") + '"><input id="koQty" type="number" step="' +
      (useAmt ? "500" : "100") + '" value="' + (val || "") + '"' + (locked ? " readonly" : "") + '><span>' + unit + '</span></div></div>' +
      '<div class="ko-quick' + (locked ? " ko-dis" : "") + '"><button data-act="rq" data-r="0.25">1/4</button><button data-act="rq" data-r="0.3333">1/3</button>' +
      '<button data-act="rq" data-r="0.5">1/2</button><button data-act="rq" data-r="1">全部</button></div>' +
      '<div class="ko-info" id="koInfo">' + infoText(side, px, useAmt ? clampLot(amtVal / (px || 1)) : qty,
        useAmt ? amtVal : amt, pct, pos, useAmt) + "</div>" +
      '<div class="ko-row2"><span class="ko-lb">委托</span><span class="ko-seg" id="koOType">' +
      '<button class="on" data-act="otype" data-v="limit">限价</button><button data-act="otype" data-v="market">市价</button>' +
      "</span>" + (isBuy ? "" :
        '<span class="ko-lb" style="margin-left:auto">可卖 <b>' + availQty(st.code) + "</b> 股</span>") + "</div>" +
      '<button class="ko-submit ' + (isBuy ? "buy" : "sell") + '" data-act="submit" data-side="' + side + '">' +
      (isBuy ? "确认买入" : "确认卖出") + "</button>" + pendRowHtml();
  }

  function pendRowHtml() {
    var pend = (st.orders || []).filter(function (o) {
      return o.ts_code === st.code && (o.status === "REPORTED" || o.status === "PARTIAL");
    });
    if (!pend.length) return "";
    var o = pend[0];
    var remain = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0));
    return '<div class="ko-pend">挂单 ' + pend.length + " 笔 · " + fmt(o.limit_price) + " ×" + money(remain) +
      (o.status === "PARTIAL" ? "（已成交 " + money(o.filled_qty) + "）" : "") +
      '<button class="ko-mini" data-act="ocancel" data-id="' + esc(o.paper_order_id) + '">撤单</button></div>';
  }

  // 挂单行原地同步（不重画面板，保留用户已填的价格/数量）
  function syncPendRow() {
    if (st.tab !== "buy" && st.tab !== "sell") return;
    var body = $("koBody");
    if (!body) return;
    var pend = (st.orders || []).filter(function (o) {
      return o.ts_code === st.code && (o.status === "REPORTED" || o.status === "PARTIAL");
    });
    var el = body.querySelector(".ko-pend");
    if (!pend.length) { if (el) el.remove(); return; }
    var o = pend[0];
    var remain = Math.max(0, (num(o.qty) || 0) - (num(o.filled_qty) || 0));
    var inner = "挂单 " + pend.length + " 笔 · " + fmt(o.limit_price) + " ×" + money(remain) +
      '<button class="ko-mini" data-act="ocancel" data-id="' + esc(o.paper_order_id) + '">撤单</button>';
    if (el) { el.innerHTML = inner; return; }
    el = document.createElement("div");
    el.className = "ko-pend";
    el.innerHTML = inner;
    body.appendChild(el);
  }

  function clampLot(n) { n = Math.floor(n || 0); return n >= 100 ? Math.floor(n / 100) * 100 : 0; }
  function infoText(side, px, qty, amt, pct, pos, amountMode) {
    // 费用口径与 PaperBroker 一致：佣金万 1 + 过户费万 0.1（买，合计万 1.1）；卖出再加印花税万 5（合计万 6.1）
    var fee = side === "buy" ? amt * 0.00011 : amt * 0.00061;
    if (side === "buy") {
      var maxQty = px ? clampLot(availCash() / px) : 0;
      var tail = pct ? " · 占总资产 " + pct.toFixed(1) + "%" : "";
      if (amountMode) {
        return "≈ " + money(qty) + " 股 · 金额 ¥" + money(amt) + " · 费 ≈¥" + fee.toFixed(2) + tail;
      }
      return "可买 " + money(maxQty) + " 股 · 金额 ≈ ¥" + money(amt) + " · 费 ≈¥" + fee.toFixed(2) + tail;
    }
    return "持仓 " + (pos ? money(pos.qty) : 0) + " 股 · 金额 ≈ ¥" + money(amt) +
      " · 费 ≈¥" + fee.toFixed(2) +
      (pct ? " · 占持仓 " + pct.toFixed(1) + "%" : "");
  }

  function condBodyHtml() {
    var q = st.quote || {};
    var t = st.condType || "stop_loss";
    var isTime = t === "time_order";
    var isTrail = t === "trailing_sell" || t === "rebound_buy";
    var isLine = t === "breakeven_stop" || t === "ma5_break";
    var isSignal = t === "signal_buy";
    var px = priceNow();
    var h = '<div class="ko-line"><span>现价 <b>' + fmt(q.last) + "</b></span><span>涨停 " + fmt(q.limit_up) + " 跌停 " + fmt(q.limit_down) + "</span></div>" +
      '<div class="ko-row"><label>类型</label><div class="ko-inp ko-sel"><select id="koCType">';
    Object.keys(COND_LABEL).forEach(function (k) {
      h += '<option value="' + k + '"' + (k === t ? " selected" : "") + ">" + COND_LABEL[k] + "</option>";
    });
    h += "</select></div></div>" +
      '<div class="ko-hint">' + esc(COND_HINT[t]) + "</div>";
    if (isTime) {
      h += '<div class="ko-row"><label>时间</label><div class="ko-inp"><input id="koCAt" type="time" value="14:55"></div></div>' +
        '<div class="ko-row2"><span class="ko-lb">方向</span><span class="ko-seg" id="koCSide">' +
        '<button class="on" data-act="cside" data-v="buy">买入</button><button data-act="cside" data-v="sell">卖出</button></span></div>';
    } else if (isTrail) {
      // 回落/反弹：不填触发价（本版语义 = 自条件单生效起跟踪峰值/谷值），只填幅度
      h += '<div class="ko-row"><label>幅度</label><div class="ko-inp"><input id="koCPct" type="number" step="0.1" value="1.5"><span>%</span></div></div>' +
        '<div class="ko-hint">自条件单生效起的' + (t === "trailing_sell" ? "最高" : "最低") +
        '价反向走这么多即触发（5s 一轮采样）</div>';
    } else if (isSignal) {
      h += '<div class="ko-row"><label>信号</label><div class="ko-inp ko-sel"><select id="koCSig">' +
        SIGNALS.map(function (p) { return '<option value="' + p[0] + '">' + p[1] + "</option>"; }).join("") +
        "</select></div></div>" +
        '<div class="ko-chint">分钟 K 闭合判定（服务端信号库同源），命中即按市价买入；手工单当日已有成交则自动引擎让开</div>';
    } else if (isLine) {
      // 保本止损 / 破五日线：不填触发价，线由成本与 MA5 决定
      h += '<div class="ko-chint">' + lineCondText(t) + "</div>";
    } else {
      var defTrig = px ? (t === "stop_loss" ? px * 0.98 : (t === "take_profit" ? px * 1.02 : px * 1.01)) : null;
      h += '<div class="ko-row"><label>触发价</label><div class="ko-inp"><input id="koCTrig" type="number" step="0.01" value="' +
        (defTrig ? fmt(defTrig) : "") + '"><span>元</span></div></div>' +
        '<div class="ko-hint">' + (t === "stop_loss" ? "必须低于现价" : "必须高于现价") + "（现价 " + fmt(px) + "）</div>" +
        '<div class="ko-chint" id="koCostHint">' + condCostText() + "</div>" +
        '<div class="ko-row2"><span class="ko-lb">ATR 缓冲</span><span class="ko-seg" id="koCBuf">' +
        '<button class="on" data-act="cbuf" data-v="0">无</button><button data-act="cbuf" data-v="0.3">0.3×ATR</button></span></div>' +
        '<div class="ko-chint">' + (t === "stop_loss"
          ? "不勾：到价就卖。勾 0.3×ATR：盘中需跌破止损线 0.3×ATR 才卖（防毛刺），14:55 后破线即卖"
          : "不勾：到价就卖。勾 0.3×ATR：需超过触发价 0.3×ATR 才卖") + "</div>";
    }
    h += '<div class="ko-row"><label>数量</label><div class="ko-inp"><input id="koCQty" type="number" step="100" value="' +
      (availQty(st.code) || posQty(st.code) || 100) + '"><span>股</span></div></div>' +
      '<div class="ko-chint" id="koQtyHint">' + condQtyText() + "</div>" +
      '<div class="ko-row2"><span class="ko-lb">委托</span><span class="ko-seg" id="koCOType">' +
      '<button class="on" data-act="cotype" data-v="market">市价</button><button data-act="cotype" data-v="limit">限价</button></span>' +
      '<span class="ko-lb" style="margin-left:auto">有效期</span><select id="koCValid" class="ko-vsel">' +
      '<option value="0">当日</option><option value="1">1 天</option><option value="3" selected>3 天</option>' +
      '<option value="5">5 天</option><option value="10">10 天</option><option value="20">20 天</option></select></div>' +
      '<div class="ko-row2"><span class="ko-lb">确认</span><span class="ko-seg" id="koCConf">' +
      '<button class="on" data-act="cconf" data-v="1">1 次</button><button data-act="cconf" data-v="2">2 次</button><button data-act="cconf" data-v="3">3 次</button></span>' +
      '<span class="ko-grp" style="margin-left:auto"><label><input type="checkbox" id="koCOco"> OCO 二选一</label></span></div>' +
      '<button class="ko-submit cond" data-act="csubmit">提交条件单</button>';
    var mine = (st.conds || []).filter(function (c) { return c.code === st.code && c.status === "ACTIVE"; });
    h += '<div class="ko-sub2"><div class="ko-sub2t">该票监控中 · ' + mine.length + " 条</div>";
    if (!mine.length) h += '<div class="ko-empty">暂无</div>';
    mine.forEach(function (c) {
      h += '<div class="ko-crow"><span class="ko-c1">' + esc(COND_LABEL[c.type] || c.type) + "</span>" +
        '<span class="ko-c2">' + condCondText(c) + "</span>" +
        '<span class="ko-c3">×' + money(c.qty) + "</span>" +
        '<button class="ko-mini" data-act="ccancel" data-id="' + esc(c.cond_id) + '">撤</button></div>';
    });
    h += "</div>";
    return h;
  }
  function condCostText() {
    var t = st.condType || "stop_loss";
    if (t === "breakout_buy" || t === "rebound_buy" || t === "time_order") return "";
    var trig = num(($("koCTrig") || {}).value);
    var p = posOf(st.code);
    var cost = p ? num(p.cost_price) : null;
    if (trig == null || cost == null || !cost) return "";
    var qty = num(($("koCQty") || {}).value) || 0;
    var pct = (trig - cost) / cost * 100;
    var pnl = (trig - cost) * qty;
    return "较成本 " + (pct >= 0 ? "+" : "") + pct.toFixed(2) + "%" +
      (qty ? " · 预期收益 " + (pnl >= 0 ? "+" : "") + pnl.toFixed(2) + " 元" : "");
  }

  function lineCondText(t) {
    var m = st.metrics || {};
    var atr = num(m.atr14), ma5 = num(m.ma5);
    var p = posOf(st.code);
    var cost = p ? num(p.cost_price) : null;
    if (t === "breakeven_stop") {
      if (!atr) return "ATR14 取不到，暂不能设（需 14 根日线）";
      return "成本 " + fmt(cost) + " · ATR14 " + fmt(atr) +
        " → 浮盈达 " + fmt(atr * 1.5) + " 后跌回 " + fmt(cost) + " 卖出";
    }
    if (ma5 == null || !atr) return "MA5 / ATR 取不到（需 5~14 根日线），暂不能设";
    return "MA5 " + fmt(ma5) + " · ATR14 " + fmt(atr) +
      " → 盘中跌破 " + fmt(ma5 - 0.3 * atr) + "｜14:57 后跌破 " + fmt(ma5) + " 卖出";
  }

  var SIGNALS = [
    ["BREAKOUT", "放量突破"], ["PULLBACK", "回踩不破"], ["VWAP_RECLAIM", "收复均价线"],
    ["HOOK_TURN", "钩头转向"], ["WEAK_TO_STRONG", "弱转强"]
  ];

  function condQtyText() {
    var t = st.condType || "stop_loss";
    var sel = $("koCSide") ? (selectedSeg("koCSide") || "buy") : "buy";
    var sideIsBuy = (t === "breakout_buy" || t === "rebound_buy" || t === "signal_buy") || (t === "time_order" && sel === "buy");
    if (sideIsBuy) return "可用资金 ¥" + money(availCash());
    var held = posQty(st.code), av = availQty(st.code);
    var lock = Math.max(0, held - av);
    return "持有 " + money(held) + " 股 · 可卖 " + money(av) + " 股" +
      (lock ? "（其中 " + money(lock) + " 股今日买入，T+1 未解锁）" : "");
  }

  function condCondText(c) {
    var s = condCondCore(c);
    if (c && c.t1_locked) s += " · T+1待解锁";
    if (c && c.blocked === "t1") s += "（今日不可卖）";
    if (c && c.valid_until) {
      var _dl = c.days_left;
      if (_dl == null) {
        var _v8 = String(c.valid_until);
        var _dt = new Date(+_v8.slice(0, 4), +_v8.slice(4, 6) - 1, +_v8.slice(6, 8));
        _dl = Math.round((_dt - new Date(new Date().toDateString())) / 86400000);
      }
      if (c.long_term) s += " · 剩" + _dl + "天";
      if (_dl <= 3) s += " ⚠即将到期";
    }
    return s;
  }
  function condCondCore(c) {
    var t = c.trigger || {};
    if (c.type === "time_order") return esc(t.at || "—") + " " + (c.side === "BUY" ? "买" : "卖");
    if (c.type === "trailing_sell" || c.type === "rebound_buy") {
      return (c.type === "trailing_sell" ? "回落 " : "反弹 ") + fmt(t.pct, 1) + "%";
    }
    return (c.side === "BUY" ? "≥ " : c.type === "stop_loss" ? "≤ " : "≥ ") + fmt(t.price);
  }

  function nameOf(o) {
    var n = String((o && (o.name || o.label)) || "").trim();
    if (n && n.indexOf("?") === -1 && n.indexOf("\ufffd") === -1) return n;   // 乱码名（??）当空处理
    return String((o && (o.ts_code || o.code)) || "").slice(0, 6);
  }

  function listBodyHtml() {
    var pend = (st.orders || []).filter(function (o) { return o.status === "REPORTED" || o.status === "PARTIAL"; });
    var h = '<div class="ko-listhd"><span>今日委托 · ' + st.orders.length + " 笔</span>" +
      (pend.length ? '<button class="ko-mini" data-act="cancelall">全撤 ' + pend.length + " 笔</button>" : "") + "</div>";
    if (!st.orders.length) h += '<div class="ko-empty">暂无委托</div>';
    st.orders.slice(0, 30).forEach(function (o) {
      var stt = STATUS_CN[o.status] || o.status;
      h += '<div class="ko-orow"><span class="ko-oc">' + esc(nameOf(o)) + "</span>" +
        '<span class="ko-os ' + (o.side === "BUY" ? "up" : "down") + '">' + (o.side === "BUY" ? "买" : "卖") + "</span>" +
        '<span class="ko-op">' + fmt(o.limit_price) + "</span>" +
        '<span class="ko-oq">' + money(o.qty) + "</span>" +
        '<span class="ko-ot">' + esc(stt) + "</span>" +
        ((o.status === "REPORTED" || o.status === "PARTIAL")
          ? '<button class="ko-mini" data-act="ocancel" data-id="' + esc(o.paper_order_id) + '">撤</button>' : "") +
        "</div>";
    });
    var act = (st.conds || []).filter(function (c) { return c.status === "ACTIVE"; });
    h += '<div class="ko-sub2t" style="margin-top:8px">监控中条件单 · ' + act.length + " 条</div>";
    if (!act.length) h += '<div class="ko-empty">暂无</div>';
    act.forEach(function (c) {
      h += '<div class="ko-crow"><span class="ko-c1">' + esc(COND_LABEL[c.type] || c.type) + "</span>" +
        '<span class="ko-c2">' + esc(nameOf(c)) + " " + condCondText(c) + "</span>" +
        '<span class="ko-c3">×' + money(c.qty) + "</span>" +
        '<button class="ko-mini" data-act="ccancel" data-id="' + esc(c.cond_id) + '">撤</button></div>';
    });
    return h;
  }

  function render() {
    var p = ensurePanel();
    if (!st.open) { p.hidden = true; return; }
    p.hidden = false;
    if (!p.querySelector(".ko-hd") || p.dataset.tab !== st.tab || p.dataset.code !== st.code) {
      p.innerHTML = shellHtml();
      p.dataset.tab = st.tab; p.dataset.code = st.code || "";
      var body = $("koBody");
      if (body) {
        body.innerHTML = st.tab === "cond" ? condBodyHtml()
          : (st.tab === "list" ? listBodyHtml() : orderBodyHtml(st.tab));
      }
    }
    paintLive();
  }

  // 只更新随行情/账户变化的文字，不动输入框（防打字被刷新吞掉）
  function paintLive() {
    if (!st.open) return;
    var q = st.quote || {};
    var pxEl = document.querySelector("#" + PANEL_ID + " .ko-px");
    if (pxEl) {
      pxEl.innerHTML = (q.last != null ? fmt(q.last) : "—") + " <i>" +
        (q.change_pct != null ? ((q.change_pct > 0 ? "+" : "") + fmt(q.change_pct) + "%") : "—") + "</i>";
    }
    var priceInp = $("koPrice"), qtyInp = $("koQty");
    // 右键菜单开着时，把「委托与条件单」的计数补上（菜单先于 /api/order/list 返回渲染）
    var mm = $("koMenu");
    if (mm && !mm.hidden) {
      var cnt = document.querySelector('#koMenu .ko-mi[data-act="list"] i');
      if (cnt) cnt.textContent = String(st.orders.length + (st.conds || []).filter(function (c) { return c.status === "ACTIVE"; }).length);
    }
    if (priceInp) {
      if (st.pricePick) {
        // 选中的快捷档（最新/买一/卖一/涨停/跌停）随行情实时刷新
        var lv = levelPrice(st.pricePick);
        if (lv != null) { priceInp.value = fmt(lv); priceInp.dataset.touched = "1"; }
      } else if (!priceInp.dataset.touched && q.last != null) {
        priceInp.value = fmt(q.last);
      }
    }
    if (qtyInp && !qtyInp.dataset.touched && st.tab !== "cond" && !(st.tab === "buy" && st.lock)) {
      // 只补空值，不覆盖用户/默认已填的数（默认 100 股是刻意给小的）
      if (!num(qtyInp.value)) {
        var isBuy = st.tab === "buy";
        var n = isBuy ? 100 : Math.min(100, availQty(st.code));
        if (n > 0) qtyInp.value = n;
      }
    }
    var info = $("koInfo");
    if (info) {
      var p = num(priceInp && priceInp.value) || priceNow() || 0;
      var raw = num(qtyInp && qtyInp.value) || 0;
      var amtMode = st.tab === "buy" && qtyMode() === "amt";
      var qy = amtMode ? clampLot(raw / (p || 1)) : raw;
      var amt = amtMode ? raw : p * qy;
      info.innerHTML = infoText(st.tab === "sell" ? "sell" : "buy", p, qy, amt,
        totalAsset() ? amt / totalAsset() * 100 : 0, posOf(st.code), amtMode);
    }
    var line = document.querySelector("#" + PANEL_ID + " .ko-line");
    if (line && (st.tab === "buy" || st.tab === "sell")) {
      line.innerHTML = '<span>可用 <b>¥' + money(availCash()) + "</b>" +
        (num(st.account && st.account.frozen_cash) > 0 ? ' <i class="ko-frz">冻 ¥' + money(st.account.frozen_cash) + "</i>" : "") +
        "</span>" +
        "<span>涨停 <b class=\"up\">" + fmt(q.limit_up) + "</b> 跌停 <b class=\"down\">" + fmt(q.limit_down) + "</b></span>";
    }
    if (st.tab === "cond") {
      var line2 = document.querySelector("#" + PANEL_ID + " .ko-line");
      if (line2) line2.innerHTML = '<span>现价 <b>' + fmt(q.last) + "</b></span><span>涨停 " + fmt(q.limit_up) + " 跌停 " + fmt(q.limit_down) + "</span>";
      var hint = document.querySelector("#" + PANEL_ID + " .ko-hint");
      if (hint && q.last != null && (st.condType === "stop_loss" || st.condType === "take_profit" || st.condType === "breakout_buy")) {
        hint.textContent = (st.condType === "stop_loss" ? "必须低于现价（现价 " : "必须高于现价（现价 ") + fmt(q.last) + "）";
      }
      var ch = document.querySelector("#" + PANEL_ID + " .ko-chint");
      if (ch) ch.textContent = condCostText();
      var qh = document.querySelector("#" + PANEL_ID + " #koQtyHint");
      if (qh) qh.textContent = condQtyText();
    }
    syncPendRow();
    syncOrderPreview();
    if (st.tab === "cond" || st.tab === "list") {
      // 列表随状态变化重画；条件单页只换列表块，**不动表单**（用户可能正在填值）
      if (st.tab === "list") {
        var bodyL = $("koBody");
        if (bodyL) bodyL.innerHTML = listBodyHtml();
      } else {
        var box = document.querySelector("#" + PANEL_ID + " .ko-sub2");
        if (box) {
          var mine = (st.conds || []).filter(function (c) { return c.code === st.code && c.status === "ACTIVE"; });
          var h = '<div class="ko-sub2t">该票监控中 · ' + mine.length + " 条</div>";
          if (!mine.length) h += '<div class="ko-empty">暂无</div>';
          mine.forEach(function (c) {
            h += '<div class="ko-crow"><span class="ko-c1">' + esc(COND_LABEL[c.type] || c.type) + "</span>" +
              '<span class="ko-c2">' + condCondText(c) + "</span>" +
              '<span class="ko-c3">×' + money(c.qty) + "</span>" +
              '<button class="ko-mini" data-act="ccancel" data-id="' + esc(c.cond_id) + '">撤</button></div>';
          });
          box.innerHTML = h;
        }
      }
    }
  }

  function snapshotCondInputs() {
    var out = {};
    ["koCTrig", "koCPct", "koCQty", "koCAt"].forEach(function (id) {
      var el = $(id); if (el) out[id] = el.value;
    });
    return out;
  }
  function restoreCondInputs(v) {
    Object.keys(v || {}).forEach(function (id) {
      var el = $(id); if (el !== null && el !== undefined && v[id] !== "") el.value = v[id];
    });
  }

  // 下单价格预览线：面板在买/卖页时，按输入框价格在图上画一条虚线（买红/卖绿）
  function syncOrderPreview() {
    var app = window.KLineApp;
    if (!app || typeof app.setOrderPreview !== "function") return;
    if (!st.open || (st.tab !== "buy" && st.tab !== "sell")) {
      if (typeof app.clearOrderPreview === "function") app.clearOrderPreview();
      return;
    }
    var px = num(($("koPrice") || {}).value);
    if (px == null || px <= 0) { if (typeof app.clearOrderPreview === "function") app.clearOrderPreview(); return; }
    app.setOrderPreview(px, st.tab);
  }

  function openPanel(side, price, condType) {
    st.open = true;
    if (side === "cond") {
      st.tab = "cond";
      if (condType) st.condType = condType;
    } else if (side === "list") {
      st.tab = "list";
    } else {
      st.tab = side === "sell" ? "sell" : "buy";
    }
    st.msg = ""; st.msgCls = "";
    st.pricePick = null;          // 每次打开从「未选档」开始
    st.dragX = null; st.dragY = null;
    var p = ensurePanel();
    p.hidden = false;
    p.dataset.tab = "";      // 强制重画面板体：每次打开都从干净的默认值开始
    render();
    // 定位：默认停靠顶部居中（2026-10-21 主人）；要换位置直接拖标题栏
    p.style.left = "0px"; p.style.top = "0px";
    var r = p.getBoundingClientRect();
    var left = Math.round((window.innerWidth - r.width) / 2);
    left = Math.min(Math.max(8, left), Math.max(8, window.innerWidth - r.width - 8));
    p.style.left = left + "px";
    p.style.top = "88px";      // 顶部停靠，但不遮住 K 线工具栏（周期/指标/工具）
    if (price != null) {
      var pi = $("koPrice");
      if (pi) { pi.value = fmt(price); pi.dataset.touched = "1"; }
      var pt = $("koCTrig");
      if (pt) { pt.value = fmt(price); syncCondPreview(); }
    }
    syncOrderPreview();
    loadContext();
    if (st.tab === "cond") syncCondPreview();
    if (!st.timer) st.timer = setInterval(function () {
      if (!st.open) { clearInterval(st.timer); st.timer = null; return; }
      loadContext();
    }, 4000);
    setTimeout(function () {
      var inp = $("koQty") || $("koCQty");
      if (inp) try { inp.focus(); inp.select(); } catch (e) {}
    }, 30);
  }

  function closePanel() {
    st.open = false;
    var p = $(PANEL_ID);
    if (p) p.hidden = true;
    if (st.timer) { clearInterval(st.timer); st.timer = null; }
    // 清掉图上的触发价预览线
    if (window.KLineApp && typeof KLineApp.clearCondPreview === "function") {
      try { KLineApp.clearCondPreview(); } catch (e) {}
    }
    if (window.KLineApp && typeof KLineApp.clearOrderPreview === "function") {
      try { KLineApp.clearOrderPreview(); } catch (e) {}
    }
  }

  function toast(text, cls) {
    st.msg = text; st.msgCls = cls || "";
    var el = $("koMsg");
    if (el) { el.textContent = text; el.className = st.msgCls; }
  }

  // ---------------------------------------------------------------- 交互
  function selectedSeg(id) {
    var el = $(id);
    if (!el) return null;
    var on = el.querySelector("button.on");
    return on ? on.getAttribute("data-v") : null;
  }
  function setSeg(btn) {
    var box = btn.parentNode;
    Array.prototype.forEach.call(box.querySelectorAll("button"), function (b) { b.classList.remove("on"); });
    btn.classList.add("on");
  }

  function onPanelClick(e) {
    var t = e.target.closest("[data-act]");
    if (!t) return;
    var act = t.getAttribute("data-act");
    if (act === "close") { closePanel(); return; }
    if (act === "tab") { /* 页签按钮由外层 data-tab 处理 */ }
    if (act === "step") {
      var pi = $("koPrice"); if (!pi) return;
      var d = num(t.getAttribute("data-d")) || 0;
      var v = (num(pi.value) || priceNow() || 0) + d;
      pi.value = v.toFixed(2); pi.dataset.touched = "1";
      clearPick();
      paintLive(); return;
    }
    if (act === "fill") {
      var f = t.getAttribute("data-f");
      var v0 = levelPrice(f);
      if (v0 == null) return;
      st.pricePick = f;                       // 选中后由 paintLive 随行情刷新
      var pi2 = $("koPrice");
      if (pi2) { pi2.value = fmt(v0); pi2.dataset.touched = "1"; }
      var pt = $("koCTrig");
      if (pt) { pt.value = fmt(v0); syncCondPreview(); }
      var box = t.parentNode;
      if (box) Array.prototype.forEach.call(box.querySelectorAll("button"), function (b) { b.classList.remove("on"); });
      t.classList.add("on");
      paintLive();
      return;
    }
    if (act === "lock") {
      var qi0 = $("koQty");
      if (!st.lock && qi0) {                 // 上锁瞬间把当前数字记下
        if (st.tab === "buy" && qtyMode() === "amt") saveAmount(num(qi0.value));
        else saveQty(num(qi0.value));
      }
      saveLock(!st.lock);
      var body0 = $("koBody");
      if (body0) body0.innerHTML = orderBodyHtml(st.tab);
      paintLive();
      toast(st.lock ? "已锁定数量/金额" : "已解锁，可修改", "ok");
      return;
    }
    if (act === "rq") {
      if (st.lock && st.tab === "buy") return toast("已锁定，先解锁才能改数量", "bad");
      var r = num(t.getAttribute("data-r")) || 0;
      var isBuy = st.tab === "buy";
      var px = num(($("koPrice") || {}).value) || priceNow() || 0;
      var qi = $("koQty");
      // 按金额模式：快捷比例算的是**金额**（可用资金 × 比例），不是股数
      if (isBuy && qtyMode() === "amt") {
        var amtQuick = Math.floor(availCash() * r);
        if (qi) { qi.value = amtQuick > 0 ? amtQuick : 1000; qi.dataset.touched = "1"; saveAmount(amtQuick); }
        paintLive();
        return;
      }
      var n;
      if (isBuy) n = clampLot(availCash() / (px || 1) * r);
      else {
        var max = availQty(st.code);
        n = r >= 1 ? max : Math.floor(max * r / 100) * 100;
      }
      var qi2 = $("koQty");
      if (qi2) { qi2.value = n > 0 ? n : 100; qi2.dataset.touched = "1"; saveQty(n > 0 ? n : 100); }
      paintLive(); return;
    }
    if (act === "otype") { setSeg(t); return; }
    if (act === "qmode") {
      if (st.lock && st.tab === "buy") return toast("已锁定，先解锁才能切换", "bad");
      setQtyMode(t.getAttribute("data-v"));
      var bodyQ = $("koBody");
      if (bodyQ) bodyQ.innerHTML = orderBodyHtml(st.tab);   // 模式切换要重画（单位/默认值都变）
      paintLive();
      return;
    }
    if (act === "cotype" || act === "cconf" || act === "cvalid" || act === "cside" || act === "cbuf") {
      setSeg(t);
      if (act === "cside") {
        var qh3 = document.querySelector("#" + PANEL_ID + " #koQtyHint");
        if (qh3) qh3.textContent = condQtyText();
      }
      return;
    }
    if (act === "cancelall") { cancelAll(); return; }
    if (act === "submit") { submit(); return; }
    if (act === "csubmit") { submitCond(); return; }
    if (act === "ocancel") { cancelOrder(t.getAttribute("data-id")); return; }
    if (act === "ccancel") { cancelCond(t.getAttribute("data-id")); return; }
  }

  function submit() {
    if (st.busy) return;
    var side = st.tab === "sell" ? "sell" : "buy";
    var price = num(($("koPrice") || {}).value);
    var raw = num(($("koQty") || {}).value) || 0;
    var amtMode = side === "buy" && qtyMode() === "amt";
    var qty = amtMode ? clampLot(raw / (price || 1)) : Math.floor(raw);
    var otype = selectedSeg("koOType") || "limit";
    var q = st.quote || {};
    if (!st.code) return toast("没有选中股票", "bad");
    if (!quoteReady()) return toast("没有实时行情，稍后再试", "bad");
    if (otype === "limit" && (!price || price <= 0)) return toast("限价单要填价格", "bad");
    if (qty <= 0) return toast(amtMode ? "金额太小，不够一手" : "数量要大于 0", "bad");
    if (side === "buy" && qty % 100) return toast("买入必须是 100 股整数倍", "bad");
    if (side === "sell" && qty > availQty(st.code)) return toast("超过持仓可卖数量", "bad");
    if (side === "buy" && price * qty > availCash() + 0.001) return toast("可用资金不足", "bad");
    if (amtMode) saveAmount(raw);
    var btn = document.querySelector("#" + PANEL_ID + " .ko-submit");
    if (btn) { btn.disabled = true; btn.textContent = "提交中…"; }
    st.busy = true;
    fetchJSON("/api/order/place", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        code: st.code, side: side, qty: qty,
        price: otype === "limit" ? price : null, order_type: otype,
        name: st.name || "", note: "panel"
      })
    }).then(function (r) {
      var o = r.order || {};
      var w = (r.warnings || []).join("；");
      if (r.order.status === "FILLED") toast("已成交 " + money(o.filled_qty) + " 股 @ " + fmt(o.filled_price), "ok");
      else toast("已挂单，等对手盘（可随时撤）" + (w ? " · " + w : ""), "ok");
      loadContext();
    }).catch(function (e) {
      toast((e && (e.detail || e.message)) || "下单失败", "bad");
    }).then(function () {
      st.busy = false;
      if (btn) { btn.disabled = false; btn.textContent = side === "buy" ? "确认买入" : "确认卖出"; }
    });
  }

  function submitCond() {
    if (st.busy) return;
    var t = ($("koCType") || {}).value || st.condType;
    var qty = Math.floor(num(($("koCQty") || {}).value) || 0);
    var payload = {
      code: st.code, type: t, qty: qty, name: st.name || "",
      order_type: selectedSeg("koCOType") || "market",
      confirm_count: Number(selectedSeg("koCConf") || 1),
      note: "panel"
    };
    var _vd = Number(($("koCValid") || {}).value || 0);
    if (_vd > 0) {
      var _d = new Date(Date.now() + _vd * 86400000);
      payload.valid_until = "" + _d.getFullYear() + String(_d.getMonth() + 1).padStart(2, "0") + String(_d.getDate()).padStart(2, "0");
    }
    if (t === "time_order") {
      payload.at = ($("koCAt") || {}).value || "14:55";
      payload.side = selectedSeg("koCSide") || "buy";
    } else if (t === "signal_buy") {
      payload.signal = ($("koCSig") || {}).value || "BREAKOUT";
    } else if (t === "breakeven_stop" || t === "ma5_break") {
      payload.buffer_atr = 0.3;      // 与 QMT 旧系统 stop_buffer_atr 同口径
    } else {
      var trig = num(($("koCTrig") || {}).value);
      if (t === "trailing_sell" || t === "rebound_buy") {
        payload.pct = num(($("koCPct") || {}).value);
      }
      var bufv = selectedSeg("koCBuf");
      if (bufv && Number(bufv) > 0) payload.buffer_atr = Number(bufv);
      payload.trigger_price = trig;
    }
    if (!st.code) return toast("没有选中股票", "bad");
    if (qty <= 0) return toast("数量要大于 0", "bad");
    var oco = $("koCOco");
    if (oco && oco.checked) payload.group = "OCO-" + st.code + "-" + Date.now();
    st.busy = true;
    fetchJSON("/api/condition/add", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (r) {
      var c = r.condition || {};
      toast("条件单已挂 " + (c.cond_id || ""), "ok");
      st.msg = "";
      loadContext();
    }).catch(function (e) {
      toast((e && (e.detail || e.message)) || "条件单提交失败", "bad");
    }).then(function () { st.busy = false; });
  }

  function cancelOrder(id) {
    if (!id) return;
    fetchJSON("/api/order/cancel", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ order_id: id })
    }).then(function () { toast("已撤单 " + id, "ok"); loadContext(); })
      .catch(function (e) { toast((e && (e.detail || e.message)) || "撤单失败", "bad"); });
  }

  function cancelAll() {
    var pend = (st.orders || []).filter(function (o) { return o.status === "REPORTED" || o.status === "PARTIAL"; });
    if (!pend.length) return;
    var done = 0, fail = 0;
    var seq = pend.reduce(function (p, o) {
      return p.then(function () {
        return fetchJSON("/api/order/cancel", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ order_id: o.paper_order_id })
        }).then(function () { done++; }).catch(function () { fail++; });
      });
    }, Promise.resolve());
    seq.then(function () {
      toast("已撤 " + done + " 笔" + (fail ? "，失败 " + fail + " 笔" : ""), fail ? "bad" : "ok");
      loadContext();
    });
  }
  function cancelCond(id) {
    if (!id) return;
    fetchJSON("/api/condition/cancel", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ cond_id: id })
    }).then(function () { toast("已撤条件单 " + id, "ok"); loadContext(); })
      .catch(function (e) { toast((e && (e.detail || e.message)) || "撤条件单失败", "bad"); });
  }

  // ---------------------------------------------------------------- 外部入口
  function chartContext(ev) {
    syncFromDom();
    if (!st.code) return;
    var r = null;
    // 蜡烛图（日/周/分钟）用 lcPriceAtY 反解，分时用 hqPriceAtY；两个都是 {price, outside}。
    try { if (window.KLineApp && KLineApp.lcPriceAtY) r = KLineApp.lcPriceAtY(ev.clientY); } catch (e) { r = null; }
    if (!r) {
      try { r = (window.KLineApp && KLineApp.hqPriceAtY) ? KLineApp.hqPriceAtY(ev.clientY) : null; } catch (e) { r = null; }
    }
    var price = (r && r.price != null) ? Number(r.price.toFixed(3)) : null;
    if (r && r.outside) price = null;      // 光标不在主图价格区：置灰，不编价格
    st._anchorX = ev.clientX; st._anchorY = ev.clientY;
    // 先拿一次最新盘口（菜单里的价格以光标价为准，不依赖网络）
    loadContext();
    openMenu(ev, price, !!(r && r.outside));
  }

  // 成本线拖拽 → 止盈/止损（2026-10-21 主人）：上拖=止盈，下拖=止损；触发价预览线由图表画
  function openCondAt(price, type) {
    syncFromDom();
    if (!st.code) return;
    var t = type === "take_profit" ? "take_profit" : "stop_loss";
    st.condType = t;
    openPanel("cond", Number(price), t);
    loadContext().then(function () {
      var px = priceNow();
      var q = availQty(st.code);
      var el = $("koCQty");
      if (el && q > 0) el.value = q;
      var ch = document.querySelector("#" + PANEL_ID + " .ko-chint");
      if (ch) ch.textContent = condCostText();
      var qh2 = document.querySelector("#" + PANEL_ID + " #koQtyHint");
      if (qh2) qh2.textContent = condQtyText();
      if (!q) {
        var p0 = posOf(st.code);
        var held = p0 && Number(p0.qty) > 0;
        toast(held ? "今日买入不可卖：条件单可先挂，明天解锁后才触发" : "该票无持仓：卖出条件单会被拒", "bad");
      } else if (px && ((t === "stop_loss" && Number(price) >= px) || (t === "take_profit" && Number(price) <= px))) {
        toast(t === "stop_loss" ? "止损价要低于现价，否则会被拒" : "止盈价要高于现价，否则会被拒", "bad");
      }
    });
  }

  function openStopAt(price) { return openCondAt(price, "stop_loss"); }

  // 拖拽止盈/止损线改价（2026-10-21 主人）：同类型只保留一条 → 服务端自动作废旧单
  function moveCondLine(type, price) {
    syncFromDom();
    if (!st.code) return;
    var t = type === "take_profit" ? "take_profit" : "stop_loss";
    // 面板可能未开（图表上直接拖线）→ 先拉一次条件单列表，不能只靠 st.conds
    fetchJSON("/api/order/list").then(function (j) {
      var old = ((j && j.conditions) || []).filter(function (x) {
        return x.code === st.code && x.type === t && x.status === "ACTIVE";
      })[0];
      if (!old) { openPanel("cond", Number(price), t); return null; }
      return fetchJSON("/api/condition/add", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: st.code, type: t, qty: old.qty, trigger_price: Number(price),
          order_type: old.order_type || "market", name: st.name || old.name || "", note: "drag"
        })
      });
    }).then(function (r) {
      if (!r) return;
      var w = (r.warnings || []).join("；");
      toast("已移到 " + Number(price).toFixed(2) + (w ? " · " + w : ""), "ok");
      loadContext();
    }).catch(function (e) {
      toast((e && (e.detail || e.message)) || "移动失败", "bad");
      loadContext();
    });
  }

  // 2026-10-21 主人：日线/分钟图右键不再弹下单菜单（全部是下单项，容易误触）；
  // 日线设条件单的入口 = 拖成本线（上拖止盈 / 下拖止损），下单请切分时或在盘口点价。
  function chartContextCandle(ev) {
    syncFromDom();
    // 2026-10-28 主人标注 48：日/周/分钟右键**恢复菜单**（加入自选、条件单预警等）。
    //   2026-10-21 曾因「原有项全是下单、容易误触」关掉；新菜单里保留买入/卖出，
    //   但默认不点不会下单，误触风险由菜单内二次确认（下单面板）承担。
    chartContext(ev);
  }

  function quickLevel(price, level, clientX, clientY) {
    syncFromDom();
    if (!st.code || !price) return;
    // 同花顺口径：点卖档=买（吃卖盘），点买档=卖（砸买盘）
    var side = String(level || "").indexOf("买") === 0 ? "sell" : "buy";
    st._anchorX = (clientX != null) ? clientX : (window.innerWidth / 2 - 130);
    st._anchorY = (clientY != null) ? clientY : 120;
    openPanel(side, Number(price));
  }

  function hook() {
    var app = window.KLineApp;
    if (!app || app.__orderHooked) return !!app;
    var _open = app.open, _setPeriod = app.setPeriod, _close = app.close;
    app.open = function (code, name, list) {
      var r = _open.apply(this, arguments);
      st.code = code || null;
      st.name = name || "";
      st.quote = null; st.orders = []; st.conds = [];
      closeMenu();
      if (st.open) render();      // 面板开着 → 直接换到新票（全局通用，不重开）
      // 2026-11-12：开图就把本票预警拉一次——否则预警价标要等右键才出现（主人实测发现）
      loadAlerts();
      return r;
    };
    // 图上附加线（预警/成本/委托/条件单）会随数据/周期重建被清掉，这里重挂（2026-11-12）
    app.onBarsLoaded = function () { try { syncChartLines(); } catch (e) {} };
    app.setPeriod = function (p) {
      var r = _setPeriod.apply(this, arguments);
      if (p) st.period = p;
      return r;      // 切周期不关面板（2026-10-21：面板已支持日线/分时）
    };
    if (typeof _close === "function") {
      app.close = function () {
        var r = _close.apply(this, arguments);
        closeMenu();
        // 2026-10-21 主人：作战面板全局通用——关 K 线不收回下单卡（面板独立取数，留在原地继续用）
        return r;
      };
    }
    app.__orderHooked = true;
    return true;
  }

  // 页签切换 / 盘口点击（事件委托到 document，避免 hook 盘口模块内部）
  document.addEventListener("click", function (ev) {
    if (Date.now() - (window.__koDragAt || 0) < 250) return;   // 拖拽收尾的 click 一律忽略
    var tab = ev.target.closest("#" + PANEL_ID + " .ko-tab[data-tab]");
    if (tab) {
      st.tab = tab.getAttribute("data-tab");
      st.msg = ""; st.msgCls = "";
      render();
      return;
    }
    var lv = ev.target.closest("#kQuotePanel .kqp-lv[data-p]");
    if (lv) {
      var p = num(lv.getAttribute("data-p"));
      var lvl = lv.getAttribute("data-lv") || "";
      if (p) quickLevel(p, lvl, ev.clientX, ev.clientY);
      return;
    }
    // 点卡片外区域**不再关闭**（2026-10-21 主人二次反馈：拖拽时误退；改用 ✕/Esc 关）
    // 外部点击关闭菜单
    var m = $("koMenu");
    if (m && !m.hidden && !ev.target.closest("#koMenu")) closeMenu();
  });
  document.addEventListener("input", function (ev) {
    var el = ev.target;
    if (!el || !el.id) return;
    if (el.id === "koPrice") {
      el.dataset.touched = "1";
      clearPick();                 // 手动改数 → 快捷档熄灭、不再跟随行情
      paintLive();
      return;
    }
    if (el.id === "koCTrig") {
      syncCondPreview();           // 图上灰色虚线跟着触发价跑
      var ch = document.querySelector("#" + PANEL_ID + " .ko-chint");
      if (ch) ch.textContent = condCostText();
      return;
    }
    if (el.id === "koCQty") {
      el.dataset.touched = "1";
      if (!st.lock || st.tab !== "buy") {
        if (st.tab === "buy" && qtyMode() === "amt") saveAmount(num(el.value));
        else saveQty(num(el.value));
        var ch2 = document.querySelector("#" + PANEL_ID + " .ko-chint");
        if (ch2) ch2.textContent = condCostText();
      }
      paintLive();
    }
  });
  document.addEventListener("change", function (ev) {
    var el = ev.target;
    if (el && el.id === "koCType") {
      st.condType = el.value;
      var body = $("koBody");
      if (body) body.innerHTML = condBodyHtml();
      syncCondPreview();          // 重画后触发价变了 → 图上预览线跟着挪
    }
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape") { closeMenu(); closePanel(); }
  }, true);
  window.addEventListener("resize", function () { closeMenu(); });

  if (!hook()) document.addEventListener("DOMContentLoaded", hook);
  window.KOrder = {
    chartContext: chartContext,
    chartContextCandle: chartContextCandle,
    openStopAt: openStopAt,
    openCondAt: openCondAt,
    moveCondLine: moveCondLine,
    quickLevel: quickLevel,
    // 2026-11-02：右键「主图设置」HTML 只读探针 —— chartContext 需要 st.code（依赖真实 DOM），
    //   无头/单测环境拿不到；留这个入口既有验证手段，也不改任何写路径。
    mainMenuHtml: function () { return mainMenuHtml(); },
    // 2026-11-02：右键「加入自选」分组子菜单的只读探针（同 mainMenuHtml 口径，不写任何东西）
    watchMenuHtml: function () { return watchMenuHtml(); },
    open: function (side, price) { openPanel(side, price); },
    close: closePanel,
    isOpen: function () { return st.open; },
    state: function () {
      return { code: st.code, tab: st.tab, open: st.open, quote: st.quote,
               orders: st.orders.length, conds: st.conds.length, msg: st.msg };
    }
  };
})();
