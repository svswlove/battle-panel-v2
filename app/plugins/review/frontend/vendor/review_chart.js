/* ==========================================================================
 * 复盘 Tab 图表化 / 卡片化模板 · 组件库（生产集成版）
 * v2.1 · 2026-10-12 · 知夏 v2 交付由 01 集成进作战面板（原 复盘_components.js）
 * 输入：RV_DATA（由 /api/review_chart.json 服务端从唯一源装配，非静态快照）
 * 输出：RVC.render(D, mount, mode) 整页渲染；RVC.renderBrief(D) / RVC.renderFull(D) 两档
 * 集成变更（v2 → v2.1）：
 *   · 预览硬编码日期/数值（10/8、11.5pp、1057/4035 等）改为读数据字段（prev_date/prev_gap_pp/intraday）
 *   · 全部段加缺段守卫（段级 miss → 占位卡，不抛异常、不白屏）
 *   · 收尾自查卡改为消费服务端装配的新鲜度清单（D.meta.freshness）
 * 纪律：
 *   1) 组件只读 RV_DATA，不发请求、不猜数；null/空 → rv-miss 占位，绝不补数。
 *   2) 颜色一律语义层（SVG 内 style="fill:var(--up)"），本文件零 hex。
 *   3) 涨红跌绿由 --up/--down 承担（面板映射主题，组件不写涨跌色值）。
 *   4) 硬原则（主人定）：同一口径只说一次；不同口径的近似指标不并列展示。
 *   5) v2 已删：异动四象散点、资金去向（流出板块 → 流入 TOP5）。保留资金增配/减配 TOP8。
 *      异动信息不丢：MD 2.3 的三条结论（含医疗美容价钱背离）收在「全窗明细」文字卡内。
 * ========================================================================== */
(function (global) {
  'use strict';

  /* ---------- 通用工具 ---------- */
  var esc = function (s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };
  var isNil = function (v) { return v === null || v === undefined || v === ''; };
  var num = function (v, n) { return isNil(v) ? '—' : Number(v).toFixed(n === undefined ? 2 : n); };
  var th = function (v, n) {                 /* 千分位（大数扫读，不改数据） */
    if (isNil(v)) return '—';
    var s = Number(v).toFixed(n === undefined ? 2 : n), p = s.split('.');
    p[0] = p[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return p.join('.'); };
  var signed = function (v, n) { return isNil(v) ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(Number(v)).toFixed(n === undefined ? 2 : n); };
  var cls = function (v) { return isNil(v) ? 'muted' : (v > 0 ? 'up' : v < 0 ? 'down' : 'muted'); };
  var sgth = function (v, n) {           /* 带符号 + 千分位（金额用；与后端 _sg_th 同形） */
    if (v === null || v === undefined || v === '') return '—';
    var x = Number(v), neg = x < 0, s = Math.abs(x).toFixed(n === undefined ? 2 : n), p = s.split('.');
    p[0] = p[0].replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '−' : (x > 0 ? '+' : '')) + p.join('.'); };
  var missing = function (why) { return '<span class="rv-miss" title="' + esc(why || '源无数据') + '">缺数</span>'; };
  var wanYi = function (v) { return isNil(v) ? '—' : num(v / 1e12, 2) + ' 万亿'; };
  var src = function (s) { return s ? '<div class="src">' + esc(s) + '</div>' : ''; };
  var headOf = function (t) { var s = String(t || '').split(/[：:（(]/)[0]; return s.length > 20 ? s.slice(0, 20) + '…' : s; };
  var card = function (title, body, sub) {
    return '<div class="card"><h2>' + esc(title) + (sub ? ' <span class="rv-sec-sub">' + esc(sub) + '</span>' : '') + '</h2>' + body + '</div>'; };
  var sec = function (no, title, sub, body) {
    return '<section class="rv-sec"><div class="rv-sec-hd"><span class="rv-sec-no">' + esc(no) + '</span>' +
      '<span class="rv-sec-t">' + esc(title) + '</span>' + (sub ? '<span class="rv-sec-sub">' + esc(sub) + '</span>' : '') + '</div>' + body + '</section>'; };
  /* 折叠容器：简报档把非重点收进来（不删内容，只降层级） */
  var fold = function (title, body) {
    return '<details class="rv-fold"><summary>' + esc(title) + '</summary><div class="rv-fold-b">' + body + '</div></details>'; };
  var quote = function (who, text) {
    return '<div class="rv-quote"><span class="who">' + esc(who) + '</span>' + esc(text) + '</div>'; };
  /* 一句结论（2026-11-08）：一个图配一句——图给形态、话给判断，不许只出图不出话。
     句子由服务端从同一批数字拼出（D.brief.*），组件不现编数。 */
  var rvline = function (t) { return t ? '<div class="rv-line">' + esc(t) + '</div>' : ''; };
  /* 我的判断（主人定 · 2026-10-21）：每块第一个子元素、永远可见、不进 <details>。
     缺 quote → 返回空串（不渲染空壳、不抛）。
     cap 行只留节名（大盘节/情绪节/…），完整来源串入 title 悬停可查（数据不丢、不重复）。 */
  var judgeBlock = function (who, text) {
    if (isNil(text) || !String(text).trim()) return '';
    var full = String(who || '').trim(), sect = full, m = full.match(/·\s*([^·]+)$/);
    if (m) sect = m[1].trim();
    return '<div class="rv-judge"' + (full ? ' title="' + esc(full) + '"' : '') + '>' +
      '<div class="rv-judge-cap"><span class="rv-judge-tag">我的判断</span>' +
      (sect ? '<span class="who">' + esc(sect) + '</span>' : '') + '</div>' +
      '<div class="t">' + esc(text) + '</div></div>'; };
  var STAGE_CLS = { '发酵': 'rv-s-fer', '高潮': 'rv-s-hot', '分歧': 'rv-s-mid', '退潮': 'rv-s-cool' };
  var STAGE_BADGE = { '发酵': 'up', '高潮': 'warn', '分歧': 'neutral', '退潮': 'down' };
  /* 序列小图阶段色：只给 db 四档主阶段语义色；其余阶段（启动/修复/冰点…）统一 --dim，不自定口径 */
  var STAGE_DOT = { '发酵': 'var(--up-solid)', '高潮': 'var(--warn-solid)', '分歧': 'var(--accent-solid)', '退潮': 'var(--down-solid)' };
  /* 个股可点出口（2026-10-17 主人定）：模板库不自建名称→代码映射，一律复用面板唯一出口
     window.kName（engine/web/index.html）——有码 → data-kname 可点、点击走既有 kNameClick；
     无码 → 纯文本 + .k-nolink 显式不可点态（不伪装可点）。
     本文件可被单独预览（无父页）→ 取不到 window.kName 时退回纯文本（宁可不点，不造假可点）。 */
  var kNameHtml = function (name, code) {
    var fn = global && global.kName;
    if (typeof fn === 'function') { try { return fn(name, code); } catch (e) { /* 回落纯文本 */ } }
    var nm = (name == null || name === '') ? code : name;
    if (nm == null || nm === '') return '—';
    return '<span class="k-nolink">' + esc(nm) + '</span>';
  };
  /* 缺段占位卡：服务端装配标 miss 的段 → 明确占位（不抛、不白屏、不编数） */
  var missCard = function (label, why) {
    return '<div class="card"><h2>' + esc(label) + '</h2><div class="rv-note">' +
      '<span class="rv-miss" title="' + esc(why || '源无数据') + '">缺数</span> ' + esc(why || '源无数据') +
      '</div></div>';
  };
  /* 段可用性判定：段对象存在、未被标 miss 且非空 */
  var segOk = function (s, need) {
    if (!s || s.miss) return false;
    if (!need) return true;
    return need.every(function (k) { return !isNil(s[k]); });
  };

  /* ================= 2026-11-05 新增 · 首屏判断层 + 六格摘要 + 假设台账 =================
   * 口径：全部只读服务端装配（md_quotes.rows / questions / ledger / six / head.key_nums），
   * 组件不重算、不拼口径、不猜数。 */
  var qOf = function (Q, no) {
    Q = Q || {};
    var rows = Q.rows || [];
    for (var i = 0; i < rows.length; i++) {
      if (rows[i].sec_no === no && rows[i].primary !== false) return rows[i];
    }
    return null;
  };
  var qText = function (Q, no) { var r = qOf(Q, no); return r ? (r.text || '') : ''; };
  var qWho = function (Q, no) { var r = qOf(Q, no); return r ? (r.s_title || '') : ''; };
  /* 按子节关键词取判断（例：四节下的「4.1 参与通道」） */
  var qBySub = function (Q, no, kw) {
    var rows = (Q || {}).rows || [];
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      if (r.primary !== false && r.s_no === no && r.sub && r.sub.indexOf(kw) >= 0) return r;
    }
    return null;
  };

  /* 每节判断带：一屏扫完今天每个节怎么看（首段可见，全文 展开） */
  function judgeBand(J) {
    var list = ((J && J.rows) || []).filter(function (r) { return r.primary !== false; });
    if (!list.length) return missCard('每节判断', (J && J.miss) || 'MD 无判断行');
    return '<div class="rv-jband">' + list.map(function (r) {
      var txt = r.text || '', full = r.full || txt;
      var long = txt.length > 96 || full.length > txt.length + 8;
      return '<div class="rv-jrow"><div class="rv-jhd">' +
        '<span class="rv-jsec">' + esc(r.s_no) + '</span>' +
        '<span class="rv-jt">' + esc(headOf(r.s_title)) + (r.sub ? ' · ' + esc(headOf(r.sub)) : '') + '</span></div>' +
        '<div class="rv-jtx' + (long ? ' rv-clamp3' : '') + '">' + esc(txt) + '</div>' +
        (long ? '<details class="rv-jdet"><summary>展开全文</summary><div class="rv-jfull">' + esc(full) + '</div></details>' : '') +
        '</div>';
    }).join('') + '</div>';
  }
  /* 今日三问：问题 / 答案 / 证据 */
  function questionsBlock(Q) {
    Q = Q || {};
    if (!(Q.rows || []).length) return missCard('今日三问', Q.miss || 'MD 首节无三问表');
    return '<div class="rv-qa">' + Q.rows.map(function (r) {
      var led = String(r.ledger || ''), tone = /hit/i.test(led) ? 'up' : /miss/i.test(led) ? 'down' : 'none';
      return '<div class="rv-qarow"><div class="rv-qaq"><span class="no">' + esc(r.n) + '</span>' + esc(r.q) + '</div>' +
        '<div class="rv-qaa">' + esc(r.a) + '</div>' +
        '<div class="rv-qae"><span class="lb">证据</span>' + esc(r.ev) + '</div>' +
        (led ? '<div class="rv-qal"><span class="rv-badge ' + tone + '">' + esc(led) + '</span></div>' : '') +
        '</div>';
    }).join('') + '</div>';
  }
  /* 假设台账：当日核销 + 当日新增待验 */
  function ledgerBlock(L) {
    L = L || {};
    var hit = L.hit || [], ms = L.miss || [], pend = L.pending || [];
    if (!hit.length && !ms.length && !pend.length) return missCard('假设台账', L.miss_note || 'hyp_ledger 无当日行');
    var h = hit.concat(ms).map(function (x) {
      var ok = x.status === 'hit';
      return '<div class="rv-led-row"><span class="rv-badge ' + (ok ? 'up' : 'down') + '">' + (ok ? 'hit' : 'miss') + '</span>' +
        '<div class="rv-led-b"><b>' + esc(headOf(x.claim)) + '</b><div class="rv-note">' + esc(x.actual || '') + '</div></div></div>';
    }).join('');
    var p = pend.map(function (x) {
      return '<div class="rv-led-row"><span class="rv-badge none">待验</span>' +
        '<div class="rv-led-b"><b>' + esc(headOf(x.claim)) + '</b><div class="rv-note">' + esc(x.test || '') +
        ' ｜ due ' + esc(x.due || '—') + '</div></div></div>';
    }).join('');
    return '<div class="rv-led"><div><div class="rv-led-hd">今日核销 ' + (hit.length + ms.length) + ' 条</div>' +
      (h || '<div class="rv-note">—</div>') + '</div>' +
      '<div><div class="rv-led-hd">今日新增待验 ' + pend.length + ' 条</div>' +
      (p || '<div class="rv-note">—</div>') + '</div></div>' +
      src((L.source || '') + (L.miss_note ? ' ｜ ' + L.miss_note : ''));
  }
  /* 六格摘要（与「六格」第四视图同源：review_six_cells_*，不重算） */
  function sixBrief(S) {
    S = S || {};
    if (!(S.cells || []).length) return missCard('六格摘要', S.miss || '六格产物缺失');
    return '<div class="rv-sixsum">' + S.cells.map(function (c) {
      var chips = (c.chips || []).slice(0, 3);
      return '<div class="rv-sixsum-card"><div class="rv-sixsum-hd"><b>' + esc(c.title) + '</b>' +
        (isNil(c.n) ? '' : '<span class="rv-badge none">' + esc(c.n) + '</span>') + '</div>' +
        '<div class="rv-sixsum-chips">' + (chips.length ? chips.map(function (x) {
          return '<span class="rv-sixsum-chip">' + esc(x.name) + (x.metric ? '<em>' + esc(x.metric) + '</em>' : '') + '</span>'; }).join('')
          : '<span class="rv-sixsum-chip muted">无命中</span>') + '</div>' +
        '<div class="rv-note rv-clamp2">' + esc(c.basis || '') + '</div>' +
        '<div class="rv-sixsum-act"><span class="lb">动作</span>' + esc(c.action || '待填') + '</div></div>';
    }).join('') + '</div>' + src(S.source);
  }
  /* 关键数（2026-11-08 主人定：首屏 ≤6 个，每颗 = 标签 + 主值 + 对照）
     服务端给结构化对象 {k,v,d}；旧载荷给纯字符串也能渲染（兼容不报错）。 */
  function keyNums(K) {
    if (!K || !K.length) return '';
    var list = K.slice(0, 6);
    return '<div class="rv-knums">' + list.map(function (x) {
      if (typeof x === 'string') return '<span class="rv-knum">' + esc(x) + '</span>';
      return '<span class="rv-knum"><span class="kl">' + esc(x.k) + '</span>' +
        '<b class="kv">' + esc(x.v) + '</b>' +
        (x.d ? '<span class="kd">' + esc(x.d) + '</span>' : '') + '</span>';
    }).join('') + '</div>';
  }

  /* 短日期显示：'2026-10-08' → '10/8'（数据驱动，替代预览硬编码） */
  var shortD = function (d) {
    var s = String(d || '');
    var m = s.match(/^(?:\d{4}-)?(\d{1,2})-(\d{1,2})$/);
    if (m) return (+m[1]) + '/' + (+m[2]);
    m = s.match(/^(\d{4})(\d{2})(\d{2})$/);
    if (m) return (+m[2]) + '/' + (+m[3]);
    return s || '前值';
  };

  /* 迷你折线（指数卡背景线，对齐盘中 .mq-spark 低透明处理） */
  function sparkPath(vals, W, H, pad) {
    if (!Array.isArray(vals) || vals.length < 2) return { line: '', area: '' };
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals), rg = (hi - lo) || 1, p = pad || 2;
    var d = vals.map(function (v, i) {
      var x = i / (vals.length - 1) * W, y = p + (H - 2 * p) * (1 - (v - lo) / rg);
      return (i ? 'L' : 'M') + x.toFixed(1) + ' ' + y.toFixed(1); }).join(' ');
    return { line: d, area: d + ' L' + W + ' ' + H + ' L0 ' + H + ' Z' }; }

  /* ================= 组件 1 · 指数卡片 =================
   * rows[] = {code,name,close,pct,high,low,ma20,d20,spark[],note,miss}
   * opts.pick = 代码白名单（简报只出 4 张关键指数）；opts.levels = 是否附结构位卡 */
  function idxCards(rows, levels, opts) {
    opts = opts || {};
    var D20_MAX = 10, all = (rows || []).slice();
    /* pick = 白名单；rest = 反选（给折叠位用，避免与简报 4 张重复同一口径数字） */
    var list = opts.pick ? opts.pick.map(function (c) {
      return all.filter(function (r) { return r.code === c; })[0]; }).filter(Boolean)
      : opts.rest ? all.filter(function (r) { return opts.rest.indexOf(r.code) < 0; }) : all;
    var cards = list.map(function (r) {
      var sp = sparkPath(r.spark, 100, 24);
      var frac = isNil(r.d20) ? 0 : Math.min(50, Math.abs(r.d20) / D20_MAX * 50);
      var maBar = isNil(r.d20) ? '<span class="rv-ma-v">' + missing('源未给该指数距 MA20') + '</span>'
        : '<span class="rv-ma-t"><i class="rv-ma-f ' + (r.d20 >= 0 ? 'above' : 'below') + '" style="width:' + frac.toFixed(1) + '%"></i></span>' +
          '<span class="rv-ma-v ' + cls(r.d20) + '">' + signed(r.d20) + '%</span>';
      var tip = r.name + ' ' + r.code + '｜收盘 ' + th(r.close) + '｜' + signed(r.pct) + '%｜距MA20 ' + signed(r.d20) + '%' +
        (r.note ? '｜' + r.note : '') + (r.miss ? '｜⚠' + r.miss : '');
      return '<div class="rv-idx" title="' + esc(tip) + '">' +
        '<svg class="rv-spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true">' +
        (sp.line ? '<path class="rv-spark-fill" d="' + sp.area + '"/><path class="rv-spark-line" d="' + sp.line + '"/>' : '') + '</svg>' +
        '<div class="rv-idx-n"><b>' + esc(r.name) + '</b><span>' + esc(r.code) + '</span></div>' +
        '<div class="rv-idx-v">' + th(r.close) + '</div>' +
        '<div class="rv-idx-p ' + cls(r.pct) + '">' + signed(r.pct) + '%</div>' +
        '<div class="rv-idx-hl">' + (isNil(r.high) && isNil(r.low) ? '日内高/低 ' + missing('高/低') : '高 ' + th(r.high) + ' ／ 低 ' + th(r.low)) + '</div>' +
        '<div class="rv-ma" title="中线=MA20 ' + th(r.ma20 != null ? r.ma20 : r.ma20_db) + '（近20收盘现算）">' + maBar + '</div>' +
        (r.miss ? '<div class="src">⚠ ' + esc(r.miss) + '</div>' : '') + '</div>';
    }).join('');
    var lv = opts.levels && levels && levels.sse;
    var lvHtml = lv ? '<div class="rv-kpi acc" style="grid-column:1/-1"><div class="k">上证 · 结构位（收盘/涨跌已在指数卡）</div>' +
      '<div class="rv-trans" style="margin-top:2px">' + [['上方压力', (lv.res && lv.res.length) ? lv.res.join(' / ') : '—'], ['MA20（多空线）', lv.ma20], ['下方支撑', (lv.sup && lv.sup.length) ? lv.sup.join(' / ') : '—']]
        .map(function (x) { return '<div class="rv-tr-row"><span class="rv-tr-n">' + esc(x[0]) + '</span><span class="rv-tr-v" style="text-align:left">' + esc(String(x[1])) + '</span><span></span></div>'; }).join('') +
      '</div>' +
      (lv.sup_miss ? '<div class="src"><span class="rv-miss">缺数</span> ' + esc(lv.sup_miss) + '</div>' : '') +
      '<div class="rv-note">八指数全部仍在 MA20 下方，没有一条均线被收复 → 反弹是「深跌后的技术修复」</div></div>' : '';
    return '<div class="rv-idx-grid' + (opts.pick ? ' rv-idx-4' : '') + '">' + cards + lvHtml + '</div>';
  }
  var BRIEF_IDX = ['880008.SH', '000001.SH', '399006.SZ', '000688.SH'];  /* 简报 4 张关键指数 */

  /* ================= 组件 2 · 涨跌家数（宽度）图文化 =================
   * 涨停/跌停的唯一数字家：情绪块引用同源、不再重复今日值 */
  function barRow(label, segs, valTxt, tip) {
    var tot = segs.reduce(function (a, s) { return a + (s.v || 0); }, 0) || 1;
    return '<div class="rv-bar-row" title="' + esc(tip || '') + '"><span class="rv-bar-lab">' + esc(label) + '</span>' +
      '<span class="rv-bar-track">' + segs.map(function (s) {
        return '<i class="rv-bar-seg ' + s.k + '" style="width:' + ((s.v || 0) / tot * 100).toFixed(2) + '%"></i>'; }).join('') + '</span>' +
      '<span class="rv-bar-val">' + valTxt + '</span></div>';
  }
  function breadthBars(B, opts) {
    opts = opts || {};
    var md = B.md || {};
    if (isNil(md.up) || isNil(md.down)) return missCard('涨跌家数 · 涨停跌停', 'sentiment 源未覆盖复盘日');
    var ratioLine = function (lab, up, dn, ratio) {
      return '<div class="rv-pct-line"><span class="who">' + esc(lab) + '</span>' +
        '<span class="bar"><i style="width:' + (up / (up + dn) * 100).toFixed(1) + '%"></i><em style="width:' + (dn / (up + dn) * 100).toFixed(1) + '%"></em></span>' +
        '<span class="num">' + esc(up) + ':' + esc(dn) + '<i>' + num(ratio, 3) + ' 比</i></span></div>'; };
    /* 盘中翻转说明：数据驱动（服务端从 MD 0.3 抽的 10:00 宽度点） */
    var intraday = '';
    (B.intraday || []).forEach(function (p) {
      if (!isNil(p.up) && !isNil(p.down)) {
        intraday = '<div class="src">盘中 ' + esc(p.t) + ' 曾为涨 ' + p.up + '/跌 ' + p.down + ' → 午后翻转（上条即今日占比，不另行重复给数）</div>';
      }
    });
    return '<div class="rv-duo">' +
      '<div class="rv-duo-hd"><span>涨跌家数（880005）</span><span>红=涨 ｜ 绿=跌</span></div>' +
      ratioLine('今日', md.up, md.down, md.ratio) +
      ratioLine('昨日', md.prev_up, md.prev_down, md.prev_ratio) +
      (opts.detail ? intraday : '') +
      barRow('涨停', [{ k: 'up', v: md.zt }, { k: 'flat', v: Math.max(0, 120 - md.zt) }], '<b class="up">' + num(md.zt, 0) + '</b> <small>昨 ' + num(md.zt_prev, 0) + '</small>',
        '涨停 ' + md.zt + '（昨日 ' + md.zt_prev + '，' + signed(md.zt - md.zt_prev, 0) + '）｜源 sentiment.zt_total，与 sector_ladder 一致') +
      barRow('跌停', [{ k: 'down', v: md.dt }, { k: 'flat', v: Math.max(0, 120 - md.dt) }], '<b class="down">' + num(md.dt, 0) + '</b> <small>昨 ' + num(md.dt_prev, 0) + '</small>',
        '跌停 ' + md.dt + '（昨日 ' + md.dt_prev + '）') +
      '<div class="rv-legend"><span><i style="background:var(--up-solid)"></i>涨停</span><span><i style="background:var(--down-solid)"></i>跌停</span>' +
      '<span><i style="background:var(--dim);opacity:.5"></i>余量（轨=120，非百分比）</span></div></div>';
  }

  /* ================= 组件 3 · AMV 大盘双轨卡（结论带内） ================= */
  function amvCard(a, opts) {
    opts = opts || {};
    if (!segOk(a, ['state', 'amv'])) return missCard('AMV 大盘双轨', a && a.miss);
    var sw = a.last_switch || {}, tone = a.state === '多' ? 'solid-up' : 'solid-down';
    var gapFrac = Math.min(100, Math.abs(a.gap_pct) / 15 * 100);
    return '<div class="rv-kpi ' + (a.state === '多' ? 'up-b' : 'down-b') + '" style="gap:5px">' +
      '<div class="k">AMV 大盘多空 · ' + esc(a.date) + '</div>' +
      '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">' +
      '<span class="v" style="font-size:1.05rem">' + th(a.amv, 1) + '</span>' +
      '<span class="rv-badge ' + tone + '">' + esc(a.state) + (sw.mark ? ' · ' + esc(sw.mark) : '') + '</span>' +
      '<span class="' + cls(a.pct) + '" style="font-weight:700;font-size:0.8125rem">' + signed(a.pct) + '% 环比</span></div>' +
      '<div class="rv-ma" title="中线=MA10"><span class="rv-bar-lab">MA10 ' + th(a.ma10, 1) + '</span>' +
      '<span class="rv-ma-t"><i class="rv-ma-f below" style="width:' + (gapFrac / 2).toFixed(1) + '%"></i></span>' +
      '<span class="rv-ma-v down">' + signed(a.gap_pct) + '%</span></div>' +
      '<div class="rv-kv"><span class="kl">切换维持</span><span class="vv">' + esc(sw.date) + ' 转' + esc(sw.dir) + '·' + esc(sw.mark) + '（第 ' + esc(a.switch_days) + ' 日）</span></div>' +
      (opts.detail ? '<div class="src">' + esc(a.md_note) + '</div>' + src('判据：' + a.caliber + ' ｜ 源：' + a.source) : '') + '</div>';
  }

  /* ================= 组件 4 · 温度卡 =================
   * 简报（dims=false）：读数 + 刻度轨 + 仓位上限徽标（仓位上限源=position_cap_latest.json，AMV 档位）
   * 完整（dims=true）：加四维得分堆叠与原值
   * 2026-11-08：J0 温度 2026-11-06 整项退役 → 本组件退化为「仓位上限卡」（AMV 档位 × 情绪修正）；
   *   旧载荷（无 retired 字段）仍走原温度渲染，不报错。 */
  function capCard(t, opts) {
    opts = opts || {};
    if (opts.dimsOnly) return '';        /* 折叠位不重画（同口径只说一次） */
    var c = t.cap || {};
    var factors = (c.factors || []).map(function (f) {
      return '<div class="rv-cap-f' + (f.applied ? ' on' : '') + '"><span>' + esc(f.detail) + '</span>' +
        '<span class="rv-badge ' + (f.applied ? 'warn' : 'none') + '">' + (f.applied ? '修正' : '不修正') + '</span></div>';
    }).join('');
    var head = '<div class="rv-cap-hd"><span class="rv-cap-num">' + (isNil(c.total_pct) ? '—' : esc(c.total_pct) + '%') + '</span>' +
      '<span class="rv-cap-lab">总仓上限</span>' +
      (isNil(c.amount) ? '' : '<span class="rv-badge none">' + th(c.amount, 0) + ' 元</span>') +
      (isNil(c.regime) ? '' : '<span class="rv-badge ' + (c.regime === '多' ? 'up' : c.regime === '空' ? 'down' : 'neutral') + '">AMV ' + esc(c.regime) + '档' +
        (isNil(c.base_pct) ? '' : ' 基准 ' + esc(c.base_pct) + '%') + '</span>') +
      (c.extreme ? '<span class="rv-badge danger">极端档：禁开新仓</span>' : '') + '</div>';
    return '<div class="rv-temp">' + head +
      (factors ? '<div class="rv-cap-factors">' + factors + '</div>' : '') +
      (c.note ? '<div class="rv-note">' + esc(c.note) + '</div>' : '') +
      src((c.source || t.source || '') +
        (t.retired_at ? ' ｜ J0 温度 ' + t.retired_at + ' 整项退役（不适用），不显示温度读数' : '')) + '</div>';
  }
  function tempGauge(t, opts) {
    opts = opts || {};
    if (t && t.retired) return capCard(t, opts);
    if (!segOk(t, ['value', 'label'])) return missCard('温度档 → 仓位上限', t && t.miss);
    var cap = t.cap || {};
    var DIMC = ['var(--temp-cool)', 'var(--accent)', 'var(--temp-warm)', 'var(--up-solid)'];
    var prevDisp = t.prev_date ? shortD(t.prev_date) : '前值';
    var head = '<div style="display:flex;align-items:baseline;gap:8px;flex-wrap:wrap">' +
      '<span class="rv-temp-read">' + esc(t.label) + '</span>' +
      (isNil(t.delta) ? '' : '<span class="rv-badge warn">较 ' + esc(prevDisp) + ' ' + signed(t.delta, 0) + ' 度</span>') +
      (isNil(cap.total_pct) ? '' : '<span class="rv-badge accent">总仓 ≤' + esc(cap.total_pct) + '%</span>') +
      (isNil(cap.single_pct) ? '' : '<span class="rv-badge neutral">单票 ≤' + esc(cap.single_pct) + '%</span>') + '</div>';
    var capSrc = '仓位上限：AMV ' + esc(cap.amv_regime || '—') + '档 → 总仓 ≤' + esc(isNil(cap.total_pct) ? '—' : cap.total_pct) + '%'
      + (cap.amv_extreme ? '（极端档：禁开新仓，不强平）' : '') + ' ｜ 源：position_cap_latest.json（AMV 档位口径）';
    var track = '<div class="rv-temp-track"><span class="rv-temp-prev" style="left:' + Math.min(100, isNil(t.prev) ? 0 : t.prev) + '%" title="' + esc(prevDisp) + ' ' + num(t.prev, 0) + '°C"></span>' +
      '<span class="rv-temp-mark" style="left:calc(' + Math.min(100, t.value) + '% - 1.5px)"></span></div>' +
      '<div class="rv-temp-scale"><span>0</span><span>25</span><span>50</span><span>75</span><span>100</span></div>';
    var dimsHtml = (t.dims || []).map(function (d, i) {
      return '<i style="flex:' + d.score + ';background:' + DIMC[i % 4] + '" title="' + esc(d.k + ' ' + d.score + ' 分：' + d.v) + '"></i>'; }).join('');
    var dimsLegend = function (refFallback) { return (t.dims || []).map(function (d, i) {
      return '<span><i style="background:' + DIMC[i % 4] + '"></i>' + esc(d.k) + ' <b>' + d.score + '</b>' +
        '<span class="rv-ref">' + esc(d.ref || refFallback) + '</span></span>'; }).join(''); };
    if (opts.dimsOnly) {   /* 折叠位：读数/仓位已在上方卡唯一呈现，此处只补四维得分与原始数值 */
      return '<div class="rv-temp">' +
      '<div class="rv-dims" title="四维得分堆叠（宽度=得分占比）">' + dimsHtml + '</div>' +
      '<div class="rv-dims-legend">' + dimsLegend('') + '</div>' +
      (t.note ? '<div class="rv-note">' + esc(t.note) + '</div>' : '') + '</div>';
    }
    if (!opts.dims) return '<div class="rv-temp">' + head + track + '<div class="rv-note">' + esc(t.quality) + '</div>' + src(capSrc) + '</div>';
    return '<div class="rv-temp">' + head + track +
      '<div class="rv-dims" title="四维得分堆叠（宽度=得分占比）">' + dimsHtml + '</div>' +
      '<div class="rv-dims-legend">' + dimsLegend('数值同源·见对应卡') + '</div>' +
      '<div class="rv-note">' + esc(t.note) + '</div>' +
      src('定性：' + t.quality + ' ｜ ' + capSrc + ' ｜ 源：' + t.source) + '</div>';
  }

  /* ================= 组件 5 · 板块发散条（前排 / 退潮 / 资金Δ） =================
   * opts.n = 截断条数（简报 TOP5）；mode='pct'|'amv'|'wd'
   *   pct → 指数涨跌（r.pct，价维度）
   *   amv → 板块 AMV 环比（r.amv_pct，钱维度）
   *   wd  → 权重变化 pp（r.wd_pp）
   * 两字段含义不同，禁止互替（源 = sector_temp_latest.json 的 pct / amv_pct）。 */
  var SECTOR_MODES = {
    pct: { key: 'pct', dec: 2, unit: '%', label: '涨跌' },
    amv: { key: 'amv_pct', dec: 2, unit: '%', label: 'AMV环比' },
    wd: { key: 'wd_pp', dec: 3, unit: 'pp', label: '权重Δ ' }
  };
  function sectorBars(rows, mode, opts) {
    opts = opts || {};
    if (!rows || !rows.length) return missCard('板块发散条', 'sector_temp 源未覆盖复盘日');
    var M = SECTOR_MODES[mode] || SECTOR_MODES.pct;
    var key = M.key, dec = M.dec, unit = M.unit;
    /* opts.n = 取前 n（简报 TOP5）；opts.skip = 跳过前 n（折叠位只补剩下的，不重复已展内容） */
    var list = rows;
    if (opts.skip) list = rows.slice(opts.skip);
    if (opts.n) list = list.slice(0, opts.n);
    var base = mode === 'wd' ? 1 : 5;
    var vmax = Math.max.apply(null, list.map(function (r) { return Math.abs(r[key] || 0); }).concat([base]));
    return '<div class="rv-diverge">' + list.map(function (r) {
      var raw = r[key], nul = isNil(raw), v = nul ? 0 : raw;
      var w = Math.min(50, Math.abs(v) / vmax * 50);
      var tip = r.name + ' ' + r.code + '｜' + M.label + (nul ? '—' : signed(v, dec) + unit) +
        '｜AMV态 ' + r.state + '｜权重 ' + num(r.weight_pct) + '%';
      return '<div class="rv-dv-row" title="' + esc(tip) + '">' +
        '<span class="rv-dv-n">' + esc(r.name) + '<i class="rv-dv-chip ' + (r.state === '多' ? 'm' : 'k') + '">' + esc(r.state) + '</i></span>' +
        '<span class="rv-dv-t"><i class="' + (v >= 0 ? 'p' : 'n') + '" style="width:' + w.toFixed(1) + '%"></i></span>' +
        '<span class="rv-dv-v ' + (nul ? 'muted' : cls(v)) + '">' + (nul ? '—' : signed(v, dec)) + '</span></div>';
    }).join('') + '</div>' + (opts.cap ? '<div class="src">' + esc(opts.cap) + '</div>' : '');
  }

  /* ================= 组件 6 · 涨停梯度阶梯图 ================= */
  function ladderSteps(L) {
    if (!L || L.miss || !(L.boards || []).length) return missCard('涨停梯度 · 阶梯图', (L && L.miss) || 'sector_ladder 缺失');
    var boards = (L.boards || []).slice().sort(function (a, b) { return b.count - a.count; });
    return '<div class="rv-lad-grid">' + boards.map(function (b) {
      var Hn = Math.max(b.H || 1, 1), cnt = [], k, hollow = {};
      for (k = 1; k <= Hn; k++) cnt.push(b.ladder && b.ladder[String(k)] != null ? b.ladder[String(k)] : 0);
      var cmax = Math.max.apply(null, cnt.concat([1]));
      (b.gap_detail || []).forEach(function (g) { hollow[g] = 1; });
      return '<div class="rv-lad">' +
        '<div class="rv-lad-hd"><b>' + esc(b.name) + '</b>' +
        '<span class="rv-badge ' + (b.state === '多' ? 'up' : 'down') + '">' + esc(b.level) + '·' + esc(b.state) + '</span>' +
        '<span class="rv-badge ' + (b.grade === '平塔' ? 'none' : 'warn') + '">' + esc(b.grade) + '</span>' +
        '<span class="rv-lad-cap" style="margin-left:auto">涨停 <b style="font-family:var(--font-num)">' + b.count + '</b> ｜ H' + b.H + ' ｜ gap ' + b.gap + '</span></div>' +
        '<div class="rv-steps" title="横轴=连板层级，柱高=家数；虚线框=断层空洞">' + cnt.map(function (c, i) {
          var kk = i + 1, lead = kk === b.H, h = c > 0 ? Math.max(6, c / cmax * 52) : 0;
          return '<div class="rv-step"><span class="n">' + (c > 0 ? c : '') + '</span>' +
            '<span class="col ' + (c > 0 ? (lead ? 'lead' : '') : (hollow[kk] ? 'hollow' : '')) + '" style="height:' + (h || 14) + 'px"></span>' +
            '<span class="k">' + kk + '板</span></div>'; }).join('') + '</div>' +
        '<div class="rv-kv" style="margin-top:3px"><span class="kl">龙头</span><span class="vv">' + kNameHtml(b.leader, b.leader_code) + ' ' + b.leader_cnt + '板 · ' + esc(b.leader_time) + (b.early ? '（早盘封）' : '（午后/尾盘）') + '</span></div>' +
        '<div class="rv-kv"><span class="kl">封单比 / 尾盘占比</span><span class="vv">' + num(b.seal_ratio, 1) + '% ／ ' + num(b.tail_pct, 0) + '%</span></div>' +
        (b.gap > 0 ? '<div class="rv-gap-note">⚠ 断层 gap=' + b.gap + '（空 ' + esc((b.gap_detail || []).join(',') || '—') + ' 板）｜入选 ' + esc(b.reason) + '</div>'
          : '<div class="src">入选 ' + esc(b.reason) + '</div>') + '</div>';
    }).join('') + '</div>' +
      (L.chain ? '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
      '<div class="rv-kpi up-b"><div class="k">唯一跨板块梯队</div><div class="v" style="font-size:1rem">' + esc(L.chain.name) +
      ' <small>' + (L.chain.members || []).map(function (m, i) {
        return kNameHtml(m, (L.chain.member_codes || [])[i]); }).join(' + ') + ' = ' + esc(L.chain.sum) + ' 家</small></div><div class="rv-note">' + esc(L.chain.note) + '</div></div>' +
      '<div class="rv-kpi warn-b"><div class="k">塔型判读</div><div class="rv-note">' + esc(L.md_verdict) + '</div></div></div>'
      : (L.md_verdict ? '<div class="rv-kpi warn-b" style="margin-top:var(--d-gap)"><div class="k">塔型判读</div><div class="rv-note">' + esc(L.md_verdict) + '</div></div>' : ''));
  }

  /* ================= 组件 7 · 三层传导（层条 + 缺口 + 序列小图） =================
   * 口径标签必须写：截面 amv_multi（AMV≥MA10）≠ 双轨 state=多，17 与 26.67% 不可直接比数 */
  function transmission(B) {
    if (!B || B.miss || !(B.layers || []).length) return missCard('三层传导（多头占比）', (B && B.miss) || 'amv_breadth 缺失');
    var rows = B.layers.map(function (l) {
      if (l.key === 'L2_holdings') {   /* 个股层只出文字读数：单只持仓的 100% 没有统计意义，不画条 */
        var txt = l.sample_txt || '无个股层样本';
        return '<div class="rv-tr-row" title="' + esc(txt + (l.note ? '｜' + l.note : '')) + '">' +
          '<span class="rv-tr-n">' + esc(l.label) + '</span>' +
          '<span class="rv-tr-v muted" style="grid-column:2/4;text-align:left;font-family:inherit;line-height:1.5">' +
          esc(txt) + '</span></div>';
      }
      var v = l.ratio_pct || 0, tone = v >= 40 ? '' : v >= 25 ? 'weak' : 'bad';
      var tip = l.label + ' 多头 ' + l.multi + '/' + l.valid + ' = ' + num(v, 2) + '%' + (l.note ? '｜' + l.note : '');
      return '<div class="rv-tr-row" title="' + esc(tip) + '"><span class="rv-tr-n">' + esc(l.label) + '</span>' +
        '<span class="rv-tr-t"><u style="left:' + num(B.market.ratio_pct, 2) + '%" title="大盘线 ' + num(B.market.ratio_pct, 2) + '%"></u>' +
        '<i class="' + tone + '" style="width:' + Math.min(100, v).toFixed(1) + '%"></i></span>' +
        '<span class="rv-tr-v ' + (v >= 30 ? 'up' : v >= 20 ? 'warn' : 'down') + '">' + num(v, 2) + '%</span></div>';
    }).join('');
    var ser = B.market_series || [], l2s = B.l2_series || [];
    var W = 340, Hh = 76, P = 6;
    var vals = ser.map(function (z) { return z.r; }).concat(l2s.map(function (z) { return z.r; }));
    var lo = Math.min.apply(null, vals.concat([0])), hi = Math.max.apply(null, vals.concat([1]));
    var Xp = function (i, n) { return P + (n > 1 ? i / (n - 1) : 0) * (W - 2 * P); };
    var Yp = function (v) { return P + (Hh - 2 * P) * (1 - (v - lo) / ((hi - lo) || 1)); };
    var mk = function (arr) { return arr.map(function (z, i) { return (i ? 'L' : 'M') + Xp(i, arr.length).toFixed(1) + ' ' + Yp(z.r).toFixed(1); }).join(' '); };
    var l2row = B.layers.filter(function (l) { return l.key === 'L1_sector_L2'; })[0] || {};
    var strip = '<svg viewBox="0 0 ' + W + ' ' + Hh + '" style="width:100%;height:auto" role="img" aria-label="多头家数占比近30日">' +
      '<path d="' + mk(ser) + '" fill="none" stroke="var(--accent)" stroke-width="1.3" vector-effect="non-scaling-stroke"/>' +
      '<path d="' + mk(l2s) + '" fill="none" stroke="var(--warn-solid)" stroke-width="1.3" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"/>' +
      (ser.length ? '<circle cx="' + Xp(ser.length - 1, ser.length).toFixed(1) + '" cy="' + Yp(ser[ser.length - 1].r).toFixed(1) + '" r="2.6" style="fill:var(--accent)"/>' : '') +
      '</svg><div class="rv-legend"><span><i style="background:var(--accent-solid)"></i>实线 = 大盘多头家数占比（近30日 · ' + esc(shortD(B.prev_date)) + ' ' + num(B.market.prev_ratio_pct, 2) + '%）</span>' +
      '<span><i style="background:var(--warn-solid)"></i>虚线 = 板块 L2 多头占比（近30日 · 今日值见上条）</span></div>';
    return '<div class="rv-trans">' + rows + '</div>' +
      '<div class="src">口径=截面（自身 AMV≥MA10），与「双轨 state=多 的 L2」是两个口径、不可直接比数 ｜ 白竖线=大盘占比位置 ｜ ' + esc(B.layer_note) + '</div>' +
      '<div class="rv-kv" style="margin-top:4px"><span class="kl">板块 L2 vs 大盘缺口</span><span class="vv down">' + signed(-B.gap_pp) + 'pp</span></div>' +
      (isNil(B.prev_gap_pp) ? '' : '<div class="rv-note">缺口由 ' + esc(shortD(B.prev_date)) + ' 的 ' + num(Math.abs(B.prev_gap_pp), 1) + 'pp 收窄到 ' + num(B.gap_pp, 1) + 'pp → 板块层弱势在修复，仍未与大盘同频；CONCEPT 全场最弱（赚钱效应集中在行业/业绩，非题材概念）</div>') + strip;
  }

  /* ================= 组件 8 · 情绪（两档共用底座） =================
   * full=false（简报）：阶段徽标 + 4 指标卡；涨停/跌停卡只给「变化」——今日值唯一呈现于大盘块宽度条
   * full=true（完整）：加 2板+/晋级率/溢价率 + 序列小图 + 四条核对 + 次日观察点 */
  function sentimentBlock(S, opts) {
    opts = opts || {};
    if (!S || S.miss || !S.day) return missCard('情绪 · 赚钱效应', (S && S.miss) || 'sentiment 源未覆盖复盘日');
    var d = S.day, p = S.prev, ex = S.extra || {};
    /* 6 指标（2026-11-08 主人定：数字原地完整，不再写「今日值见大盘块」）：
       涨停｜跌停｜回封率｜连板高度｜首板溢价｜涨跌家数
       每颗 = 今日值（主）+ 较昨变化 + 昨值（副）——同一张卡内不再出现割裂引用。 */
    var numOr = function (v, n) { return isNil(v) ? '—' : num(v, n); };
    var s4 = [
      { k: '涨停', v: d.zt, pv: p.zt, su: '家', c: 'up-b' },
      { k: '跌停', v: d.dt, pv: p.dt, su: '家', c: 'down-b' },
      { k: '回封率', v: d.reseal, pv: p.reseal, su: '%', dec: 2, c: 'acc', pp: true },
      { k: '连板高度', v: d.h, pv: p.h, su: '板', c: 'warn-b' },
      { k: '首板溢价', v: ex.premium_today, pv: ex.premium_prev, su: '%', dec: 2, pp: true, sg: true,
        c: 'danger-b', missNote: ex.premium_miss },
      { k: '涨 / 跌家数', v: d.up, pv: p.up, pair: d.down, pairPrev: p.down, c: 'neutral' }
    ].map(function (z) {
      if (z.pair !== undefined) {   /* 家数对：主值 = 涨/跌，副行只给昨值 */
        return '<div class="rv-kpi ' + z.c + '"><div class="k">' + esc(z.k) + '</div>' +
          '<div class="v">' + numOr(z.v, 0) + '<small> / ' + numOr(z.pair, 0) + '</small></div>' +
          '<div class="d muted">昨 ' + numOr(z.pv, 0) + ' / ' + numOr(z.pairPrev, 0) + '</div></div>';
      }
      var dv = (isNil(z.v) || isNil(z.pv)) ? null : z.v - z.pv;
      var unit = z.su === '%' ? 'pp' : z.su;
      return '<div class="rv-kpi ' + z.c + '"><div class="k">' + esc(z.k) + '</div>' +
        '<div class="v">' + (isNil(z.v) ? missing(z.missNote || '源无数据') : (z.sg ? signed(z.v, z.dec || 0) : num(z.v, z.dec || 0))) +
        (isNil(z.v) ? '' : '<small>' + (z.su || '') + '</small>') + '</div>' +
        '<div class="d ' + cls(dv) + '">' + (dv === null ? '—' : signed(dv, z.dec || 0) + ' ' + unit) +
        '｜昨 ' + numOr(z.pv, z.dec || 0) + (isNil(z.pv) ? '' : z.su) + '</div></div>';
    }).join('');
    var lite = '<div class="rv-sen-hd"><span class="rv-badge ' + (STAGE_BADGE[S.stage] || 'neutral') + ' rv-stage-lg">阶段 ' + esc(S.stage) + '</span>' +
      (isNil(S.prev_stage) ? '' : '<span class="rv-badge none">' + esc(shortD(S.prev_date)) + ' ' + esc(S.prev_stage) + '</span>') +
      '<span class="rv-note">判据：' + esc(S.stage_note) + '（judge_stage v2.1）</span></div>';
    if (!opts.full) {
      return '<div class="rv-sen-lite">' + lite + '<div class="rv-cols rv-cols-3">' + s4 + '</div>' +
        '<div class="rv-quali"><span class="who">质量提示（修复式 ≠ 进攻式发酵）</span>' + esc(S.quality_warn) + '</div></div>';
    }
    var extra = [
      { k: '2板+', v: d.lb2, p: p.lb2, c: 'acc' },
      { k: '连板晋级率', v: ex.promotion_today, p: (ex.promotion_prev || {})['2b'], c: 'warn-b', su: '%', d: ex.promotion_note },
      { k: '炸板率', v: ex.boom, p: ex.boom_prev, c: 'down-b', su: '%', dec: 1 },
    ].map(function (z) {
      return '<div class="rv-kpi ' + z.c + '"><div class="k">' + esc(z.k) + '</div>' +
        '<div class="v">' + (isNil(z.v) ? missing(z.miss || '源无数据') : num(z.v, z.dec || 0) + (z.su || '')) +
        (isNil(z.p) ? '' : '<small>昨 ' + num(z.p, z.dec || 0) + (z.su || '') + '</small>') + '</div>' +
        (z.d ? '<div class="d down">' + esc(z.d) + '</div>' : '') + '</div>';
    }).join('');
    var ser = S.series || [];
    var zmax = Math.max.apply(null, ser.map(function (z) { return z.zt || 0; }).concat([1]));
    var dmax = Math.max.apply(null, ser.map(function (z) { return z.dt || 0; }).concat([1]));
    var strip = '<div class="rv-stage-strip">' + ser.map(function (z, i) {
      var zh = Math.max(2, (z.zt || 0) / zmax * 42), dh = Math.max(2, (z.dt || 0) / dmax * 14), last = i === ser.length - 1;
      var tip = z.d + '｜' + z.stage + '｜涨停 ' + num(z.zt, 0) + ' 跌停 ' + num(z.dt, 0) + '｜高度 ' + num(z.h, 0) + ' 板｜2板+ ' + num(z.lb2, 0) + '｜回封 ' + num(z.reseal, 1) + '%';
      return '<div class="rv-stage-cell ' + (STAGE_CLS[z.stage] || '') + (last ? ' today' : '') + '" title="' + esc(tip) + '">' +
        '<div class="zc" style="height:' + zh.toFixed(1) + 'px"></div><div class="dc" style="height:' + dh.toFixed(1) + 'px"></div>' +
        '<div class="dot" style="background:' + (STAGE_DOT[z.stage] || 'var(--dim)') + '"></div><div class="lb">' + esc((z.stage || '').slice(0, 1)) + '</div>' +
        (last || i % 2 === 0 ? '<div class="dt">' + esc(z.d.slice(3)) + '</div>' : '<div class="dt"></div>') + '</div>';
    }).join('') + '</div>';
    var seen = {}; ser.forEach(function (z) { seen[z.stage] = 1; });
    var legend = Object.keys(seen).map(function (k) {
      return '<span><i style="background:' + (STAGE_DOT[k] || 'var(--dim)') + '"></i>' + esc(k) + '</span>'; }).join('');
    var unsealHit = (S.unseal || []).filter(function (u) { return u.hit; }).length;
    var unseal = (S.unseal || []).length ? ('<ul class="rv-unseal">' + S.unseal.map(function (u) {
      return '<li class="' + (u.hit ? 'yes' : 'no') + '"><span class="ic">' + (u.hit ? '⚠ 命中' : '✕ 未中') + '</span><span>' + esc(u.item) + '</span>' +
        '<span class="dt">' + esc(u.detail) + '</span></li>'; }).join('') + '</ul>' +
      '<div class="src">' + (unsealHit ? '命中 ' + unsealHit + ' 条 → 退潮判定成立' : '四条全部不命中 → 退潮判定解除，情绪修复成立') + '</div>')
      : ('<div class="rv-note">' + (S.unseal_miss ? missing(S.unseal_miss) + ' ' + esc(S.unseal_miss) : '（无条目）') + '</div>');
    var watch = (S.watch || []).length ? ('<ol class="rv-prio">' + S.watch.map(function (w2, i) {
      return '<li><span class="no">' + (i + 1) + '</span><span class="bd"><p>' + esc(w2) + '</p></span></li>'; }).join('') + '</ol>')
      : ('<div class="rv-note">' + (S.watch_miss ? missing(S.watch_miss) + ' ' + esc(S.watch_miss) : '（无条目）') + '</div>');
    if (opts.extras) {   /* 只出明细（简报折叠位用，不重画阶段徽标与 4 指标） */
      return '<div class="rv-cols rv-cols-4">' + extra + '</div>' +
        card('情绪序列 · 近 ' + ser.length + ' 个交易日（柱=涨停上/跌停下 · 底色=阶段）', strip +
          '<div class="rv-legend">' + legend + '</div>' +
          '<div class="src">' + esc(S.source) + '（全窗 ' + S.n_series + ' 日，图示末 ' + ser.length + ' 日；阶段取 db stage 原文，本模板未重划口径）</div>') +
        '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' + card('退潮四条核对', unseal) + card('次日观察点（v2.1 输出）', watch) + '</div>';
    }
    return lite.replace('<span class="rv-note">', '<span class="rv-note" style="flex:1;min-width:200px">') +
      '<div class="rv-cols rv-cols-4">' + s4 + extra + '</div>' +
      card('情绪序列 · 近 ' + ser.length + ' 个交易日（柱=涨停上/跌停下 · 底色=阶段）', strip +
        '<div class="rv-legend">' + legend + '</div>' +
        '<div class="src">' + esc(S.source) + '（全窗 ' + S.n_series + ' 日，图示末 ' + ser.length + ' 日；阶段取 db stage 原文，本模板未重划口径）</div>') +
      '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' + card('退潮四条核对', unseal) + card('次日观察点（v2.1 输出）', watch) + '</div>' +
      quote('质量提示', S.quality_warn);
  }

  /* ================= 组件 9 · 消息卡列表（POS / NEG / NEUTRAL 色块） ================= */
  function newsList(items, kind, missWhy) {
    if (!items || !items.length) {
      return missWhy ? '<div class="rv-note">' + missing(missWhy) + ' ' + esc(missWhy) + '</div>'
                     : '<div class="rv-note">（无）</div>';
    }
    var T = { pos: 'pos', neg: 'neg', neutral: 'neutral', warn: 'warn', mixed: 'mixed' };
    return '<div class="rv-news">' + items.map(function (n) {
      var t = T[n.tone] || 'neutral';
      if (kind === 'inc') {
        return '<div class="rv-news-item ' + t + '"><span class="sp"></span><div class="rv-news-b">' +
          '<div class="rv-news-hd"><span class="rv-news-t">' + esc(n.t) + '</span></div>' +
          '<div class="rv-news-m">' + esc(n.b) + '</div><div class="rv-news-a">' + esc(n.a) + '</div></div></div>';
      }
      var vCls = /✅/.test(n.v || '') ? 'up' : /🔴/.test(n.v || '') ? 'down' : 'warn';
      return '<div class="rv-news-item ' + t + '"><span class="sp"></span><div class="rv-news-b">' +
        '<div class="rv-news-hd"><span class="rv-news-t">' + esc(n.t) + '</span><span class="rv-news-v ' + vCls + '">' + esc(n.v) + '</span></div>' +
        '<div class="rv-news-m">盘面实测：' + esc(n.m) + '</div></div></div>';
    }).join('') + '</div>';
  }
  function driverBlock(D, opts) {
    opts = opts || {};
    var rows = (D.rows || []).map(function (r) { return '<div class="rv-vd"><b>' + esc(r.n + '. ' + r.k) + '</b><p>' + esc(r.d) + '</p></div>'; }).join('');
    var net = (D.net || []).map(function (z) {
      var cc = { pos: 'up-b', neg: 'down-b', warn: 'warn-b', danger: 'danger-b' }[z.tone] || 'acc';
      return '<div class="rv-kpi ' + cc + '"><div class="k">' + esc(z.k) + '</div><div class="rv-note">' + esc(z.v) + '</div></div>'; }).join('');
    var mu = (D.mutual || []).map(function (m) { return '<li><span class="no">↔</span><span class="bd"><p>' + esc(m) + '</p></span></li>'; }).join('');
    return '<div class="rv-kpi acc" style="margin-bottom:var(--d-gap)"><div class="k">当日驱动</div>' +
      '<div class="v" style="font-size:0.9375rem;line-height:1.5">' + esc(D.head) + '</div></div>' +
      (net ? '<div class="rv-cols rv-cols-4">' + net + '</div>' : '') +
      (opts.full ? (rows ? '<div class="rv-verdict" style="margin-top:var(--d-gap)">' + rows + '</div>' :
        (D.rows_miss ? '<div class="rv-note" style="margin-top:var(--d-gap)">' + missing(D.rows_miss) + ' ' + esc(D.rows_miss) + '</div>' : '')) +
        (mu ? '<div class="card" style="margin-top:var(--d-gap)"><h2>消息层互验</h2><ol class="rv-prio">' + mu + '</ol></div>' : '') : '') +
      (opts.compact ? '<div class="src">' + esc((D.src || []).join(' ｜ ')) + '</div>' : '');
  }
  /* 异动结论（2026-11-05：主源 = sector_anomaly.anomalies 按 ex_pct 降序，带 d1/d5/四象） */
  function anomalyNotes(A) {
    if (!A || A.miss || !(A.highlights || []).length) return missCard('异动板块结论（价 × 钱）', (A && A.miss) || 'sector_anomaly 缺失');
    return '<div class="rv-cols rv-cols-3">' + (A.highlights || []).slice(0, 6).map(function (h) {
      return '<div class="rv-kpi ' + (h.tone === 'warn' ? 'warn-b' : 'up-b') + '"><div class="k">' + esc(h.name) +
        (h.level ? ' <span class="rv-sixsum-chip" style="margin-left:2px">' + esc(h.level) + '</span>' : '') + '</div>' +
        '<div class="v" style="font-size:1rem"><span class="' + cls(h.pct) + '">' + signed(h.pct) + '%</span> <small>d1 ' + signed(h.d1, 3) + ' / d5 ' + signed(h.d5, 3) + '</small></div>' +
        '<div class="rv-note">' + esc(h.quadrant || h.tag) + (isNil(h.flow_yi) ? '' : ' ｜ 资金 ' + signed(h.flow_yi, 1) + ' 亿') + '</div></div>'; }).join('') + '</div>' +
      (isNil(A.flow_summary) ? '' : '<div class="rv-note" style="margin-top:6px">' + esc(A.flow_summary) + '</div>') +
      '<div class="src">d1/d5 = AMV 份额迁移（活跃度相对变化，非资金）｜「资金」= L2 主力净额（flow_calc）——两列不同义，不可互比（§8.5）</div>' +
      src(A.source);
  }

  /* ================= 组件 10 · 持仓：两本账分开（2026-11-08 主人定） =================
   * 实盘 = data/panel/real_account.json（唯一账本）；纸面 = engine/state/paper_account.json。
   * 纪律：
   *   · 两本账并排显示、**不合并成一张表**；互不校验、互不比较（差额是正常的，不是超配）；
   *   · QMT 缓存（real_positions.json）只作 degraded 连接提示，不进任何读数；
   *   · 888880 新标准券为质押券，不参与市值/总资产（服务端已排除，前端不再乘任何金额）。
   * opts.closed = 是否展开已平仓明细（简报放在折叠位）。 */
  function posCards(P, opts) {
    opts = opts || {};
    if (!P || (!P.real && !P.paper)) return missCard('复个股 · 持仓', (P && P.miss) || '两本账都读不到');
    var R = P.real || {}, A = P.paper || {};
    var bookHd = function (b, ledger) {
      return '<div class="rv-book-hd"><b>' + esc(b.book) + '</b>' +
        '<span class="rv-book-src" title="' + esc(ledger) + '">' + esc(ledger) + '</span>' +
        (b.empty ? '<span class="rv-badge neutral">空仓</span>'
                : '<span class="rv-badge warn">持仓 ' + esc(b.positions_n) + ' 只</span>') + '</div>';
    };
    var kv = function (k, v, tone) {
      return '<div class="rv-book-kv"><span>' + esc(k) + '</span><b' + (tone ? ' class="' + tone + '"' : '') + '>' + v + '</b></div>';
    };
    var real = '', paper = '';
    if (R.book) {
      var pend = (R.closed || []).filter(function (c) { return isNil(c.realized); });
      real = '<div class="rv-book">' + bookHd(R, R.ledger) +
        '<div class="rv-book-nums">' +
        kv('持仓', R.empty ? '<b>空仓</b>' : esc(R.positions_n) + ' 只') +
        kv('已实现', isNil(R.realized) ? '—' : sgth(R.realized, 2), R.realized < 0 ? 'down' : 'up') +
        kv('平仓', R.closed_n + ' 笔 · ' + R.realized_n + ' 笔有账') +
        '</div>' +
        '<div class="src">账本 ' + esc(R.status || '—') + '（as_of ' + esc(R.as_of || '—') + '）' +
        (pend.length ? ' ｜ ' + pend.length + ' 笔待交割单回填：' + pend.map(function (c) { return esc(c.name || c.code); }).join('、') : '') +
        (isNil(R.realized_meta) ? '' : ' ｜ meta.realized_pnl_gross_known ' + sgth(R.realized_meta, 2)) + '</div>' +
        (R.note ? '<div class="rv-note rv-clamp3" title="' + esc(R.note) + '">' + esc(R.note) + '</div>' : '') +
        '</div>';
    }
    if (A.book) {
      paper = '<div class="rv-book">' + bookHd(A, A.ledger) +
        '<div class="rv-book-nums">' +
        kv('现金', th(A.cash, 2)) +
        kv('总资产', th(A.total, 2) + (A.empty ? '（空仓=现金）' : '')) +
        kv('已实现', isNil(A.realized) ? '—' : sgth(A.realized, 2) + (isNil(A.realized_pct) ? '' : '（' + signed(A.realized_pct, 2) + '%）'),
           A.realized < 0 ? 'down' : 'up') +
        '</div>' +
        '<div class="src">trade_date ' + esc(A.trade_date || '—') + '（updated ' + esc(A.updated_at || '—') + '）' +
        (isNil(A.closed_trades) ? '' : ' ｜ 已平 ' + esc(A.closed_trades) + ' 笔 / 胜 ' + esc(A.wins) + ' / 胜率 ' + esc(A.win_rate) + '%') + '</div>' +
        '</div>';
    }
    var deg = P.degraded
      ? '<div class="rv-degraded"><b>⚠ QMT 柜台 ' + esc(P.degraded.status) + '</b>（最后同步 ' + esc(P.degraded.last_synced_at || '—') + '）——' +
        esc(P.degraded.caliber || '') + '</div>'
      : '';
    var head = '<div class="rv-cols rv-cols-2">' + real + paper + '</div>' + deg;
    if (!opts.closed) return head;
    var closed = (R.closed || []);
    var rows = closed.map(function (c) {
      return '<div class="rv-cl-row"><span>' + esc(c.code) + '</span><span>' + kNameHtml(c.name, c.code) + '</span>' +
        '<span>' + (isNil(c.qty) ? '—' : num(c.qty, 0)) + '</span><span>' + (isNil(c.cost) ? '—' : num(c.cost, 3)) + '</span>' +
        '<span>' + (isNil(c.close) ? '—' : num(c.close, 3)) + '</span>' +
        '<span class="' + cls(c.realized) + '">' + (isNil(c.realized) ? '<span class="rv-badge none">待回填</span>' : sgth(c.realized, 2)) + '</span>' +
        '<span>' + esc(c.closed_at) + '</span></div>';
    }).join('');
    return head +
      '<div class="rv-closed"><div class="rv-cl-hd">实盘已平仓 ' + closed.length + ' 笔（盈亏为含费前口径，未回填的不补数）</div>' +
      '<div class="rv-cl-row hd"><span>代码</span><span>名称</span><span>数量</span><span>成本</span><span>卖出</span><span>已实现</span><span>平仓时间</span></div>' +
      rows + '</div>' +
      (P.risk ? quote('⚠ 风险提示', P.risk) : '');
  }

  /* ================= 组件 10b · 板块方向（六格产物，2026-11-08） =================
   * 四块：强共振 / 共振流出 / 涨停集中 / 持续吸金；每块 top3 chips + 依据 + 动作。
   * 数据全部来自 review_six_cells_*.json（生产者产物），本组件不重算、不改判据。 */
  function sectorDirection(S) {
    var D = (S || {}).direction;
    if (!D || !(D.blocks || []).length) {
      return '<div class="rv-note">' + missing('六格产物缺失') + ' 板块方向：review_six_cells_*.json 不可读（不补数）</div>';
    }
    return '<div class="rv-dirs">' + D.blocks.map(function (b) {
      var chips = (b.chips || []).map(function (x) {
        return '<span class="rv-dir-chip">' + esc(x.name) + (x.metric ? '<em>' + esc(x.metric) + '</em>' : '') + '</span>';
      }).join('');
      var meta = '';
      if (b.key === 'limitup_concentration') {
        var bits = [];
        if (!isNil(b.hhi)) bits.push('HHI ' + esc(b.hhi) + (isNil(b.hhi_ma5) ? '' : '（5 日均 ' + esc(b.hhi_ma5) + '）'));
        if (!isNil(b.top3_share)) bits.push('前三占 ' + esc(b.top3_share) + '%');
        if (!isNil(b.first_board_ratio)) bits.push('首板 ' + esc(b.first_board_ratio) + '%');
        if (!isNil(b.max_height)) bits.push('最高 ' + esc(b.max_height) + ' 板');
        if (bits.length) meta = '<div class="rv-dir-meta">' + bits.join(' ｜ ') + '</div>';
      }
      var full = String(b.action || '');
      var short = full.length > 140 ? full.slice(0, 140) + '…' : full;
      return '<div class="rv-dir"><div class="rv-dir-hd"><b>' + esc(b.title) + '</b>' +
        (isNil(b.n) ? '' : '<span class="rv-badge none">' + esc(b.n) + '</span>') + '</div>' +
        '<div class="rv-dir-chips">' + (chips || '<span class="rv-dir-chip muted">无命中</span>') + '</div>' + meta +
        '<div class="rv-note rv-clamp2" title="' + esc(b.basis || '') + '">依据：' + esc(b.basis || '—') + '</div>' +
        '<div class="rv-dir-act"><span class="lb">动作</span>' + esc(short) +
        (full.length > short.length ? '<details class="rv-jdet"><summary>展开动作全文</summary><div class="rv-jfull">' + esc(full) + '</div></details>' : '') +
        '</div></div>';
    }).join('') + '</div>' + src(D.source);
  }

  function gateBlock(G) {
    if (!G || (!(G.rows || []).length && !(G.gates || []).length && !G.final)) return missCard('仓位闸门 / 准备买', (G && G.miss) || 'gate 段缺失');
    /* 2026-11-05：主源 = MD 0.1「仓位闸门三因子」表（因子/读数/是否修正）+ 最终百分比与金额 */
    var rows = '<div class="rv-news">' + (G.rows || []).map(function (r) {
      var detail = r.detail || (r.fix ? '修正：' + r.fix : '');
      return '<div class="rv-news-item ' + (r.tone === 'danger' ? 'neg' : 'neutral') + '"><span class="sp"></span><div class="rv-news-b">' +
        '<div class="rv-news-hd"><span class="rv-news-t">' + esc(r.k) + '</span>' +
        '<span class="rv-badge ' + (r.tone === 'danger' ? 'danger' : 'none') + '" style="margin-left:auto">' + esc(r.v) + '</span></div>' +
        '<div class="rv-news-m">' + esc(detail) + '</div></div></div>'; }).join('') + '</div>' +
      (G.final && (G.final.pct != null || G.final.raw) ? '<div style="margin-top:8px"><span class="rv-badge accent">最终 ' +
        esc(G.final.raw || ((G.final.pct || '—') + '%')) + '</span></div>' : '');
    var LAMP_CLS = { '红': 'hi', '黄': 'mid', '绿': 'lo' };   /* 类名用 ASCII，中文只作文案 */
    var lamps = (G.gates || []).length
      ? '<div class="rv-gates">' + G.gates.map(function (g) {
        return '<div class="rv-gate ' + (LAMP_CLS[g.lamp] || '') + '"><b>' + esc(g.layer) + '</b> <span class="lamp">' + esc(g.lamp) + '</span><p>' + esc(g.detail) + '</p></div>'; }).join('') + '</div>'
      : '<div class="rv-note">' + missing(G.gates_miss || '三层闸门无数据') + ' ' + esc(G.gates_miss || '') + '</div>';
    return '<div class="rv-cols rv-cols-2">' + card('仓位闸门三因子（因子 / 读数 / 是否修正）', rows) +
      card('三层闸门（任一层红不按买入键）', lamps) + '</div>' + (G.verdict ? quote('结论', G.verdict) : '') + src(G.source);
  }

  /* ================= 组件 11 · 情景-应对双栏卡（按层分组） =================
   * opts.open = 展开层白名单（简报：纪律/情绪）；其余层自动折叠 */
  function scenarioCards(S, opts) {
    opts = opts || {};
    if (!S || !(S.rows || []).length) return missCard('情景-应对', (S && S.miss) || '情景表缺失');
    var rows = S.rows || [];
    /* 2026-11-05：MD 六节四列表（情景/触发/概率/应对）→ 平铺卡，带概率徽标 */
    if (!isNil(rows[0].prob)) {
      return '<div class="rv-sc-grid">' + rows.map(function (r) {
        return '<div class="rv-sc"><div class="rv-sc-hd"><span class="id">' + esc(r.id) + '</span>' +
          '<span class="rv-badge warn" style="margin-left:auto">' + esc(r.prob) + '</span></div>' +
          '<div class="rv-sc-body"><div class="rv-sc-col"><div class="h">触发条件</div><div class="t">' + esc(r.trigger) + '</div></div>' +
          '<div class="rv-sc-col act"><div class="h">应对</div><div class="t">' + esc(r.action) + '</div></div></div></div>'; }).join('') + '</div>' +
          src(S.source);
    }
    var groups = {}, order = [];
    (S.rows || []).forEach(function (r) {
      var k = r.layer_cn || r.layer;
      if (!groups[k]) { groups[k] = []; order.push(k); }
      groups[k].push(r); });
    var open = opts.open;
    return '<div style="display:flex;flex-direction:column;gap:var(--d-gap)">' + order.map(function (k) {
      var tone = { '纪律': 'bad', '选股': 'ok', '大盘': 'warn' }[k] || '';
      var inner = '<div class="rv-sc-grid">' + groups[k].map(function (r) {
        return '<div class="rv-sc"><div class="rv-sc-hd"><span class="id">' + esc(r.id) + '</span><b>' + esc(headOf(r.trigger)) + '</b></div>' +
          '<div class="rv-sc-body"><div class="rv-sc-col"><div class="h">情景 / 触发条件</div><div class="t">' + esc(r.trigger) + '</div></div>' +
          '<div class="rv-sc-col act ' + tone + '"><div class="h">应对</div><div class="t">' + esc(r.action) + '</div></div></div></div>'; }).join('') + '</div>';
      if (!open || open.indexOf(k) >= 0) {
        return '<div><div class="rv-sec-hd" style="margin-bottom:8px"><span class="rv-sec-t" style="font-size:0.9375rem">层：' + esc(k) + '</span>' +
          '<span class="rv-sec-sub">' + groups[k].length + ' 条</span></div>' + inner + '</div>';
      }
      return fold('层：' + k + '（' + groups[k].length + ' 条 · 点开看）', inner);
    }).join('') + '</div>' + (opts.detail ? src(S.source + ' ｜ 目标交易日 ' + S.trade_date + ' ｜ ' + S.plan_version) : '');
  }

  /* ================= 组件 12 · 优先级列表 / 缺口清单 ================= */
  function prioList(T, opts) {
    opts = opts || {};
    if (!T || !(T.rows || []).length) return missCard('盯盘重点', (T && T.miss) || 'MD 五节缺失');
    return '<ol class="rv-prio">' + T.rows.map(function (r) {
      return '<li class="' + r.tone + '"><span class="no">' + r.p + '</span><span class="bd"><b>' + esc(r.k) + '</b><p>' + esc(r.v) + '</p></span></li>'; }).join('') + '</ol>' +
      (opts.detail ? '<div class="src">' + esc(T.src) + ' ｜ 目标交易日 ' + esc(T.date) + '</div>' : '');
  }
  function gapList(G, note) {
    if (!G || !G.length) {
      return '<div class="rv-gap"><b>无缺口</b><span>' + esc(note || '今日无未完成项') + '</span></div>';
    }
    return '<div class="rv-gaps">' + G.map(function (g) {
      return '<div class="rv-gap"><b>' + esc(g.k) + '</b><span>' + esc(g.v) + '</span></div>'; }).join('') + '</div>';
  }

  /* ================= 组件 13 · 明细件（成交额 / 多头板块 / 自查 / 口径脚注） ================= */
  function turnoverCard(t) {
    if (!t || t.miss) return missCard('成交额（收盘定格）', (t && t.miss) || '源缺失');
    return '<div class="rv-cols rv-cols-2">' +
      '<div class="rv-kpi acc"><div class="k">两市成交</div><div class="v">' + wanYi(t.total) + '<small>' + num(t.total / 1e8, 0) + ' 亿</small></div>' +
      '<div class="d ' + cls(t.delta_pct) + '">' + (t.delta_pct > 0 ? '放量 ' : t.delta_pct < 0 ? '缩量 ' : '') + signed(t.delta_pct, 0) + '% vs ' + esc(shortD(t.prev_date)) + ' ' + num(t.prev_total_wan_yi, 2) + ' 万亿</div></div>' +
      '<div class="rv-kpi"><div class="k">沪 / 深</div><div class="v" style="font-size:1rem">' + num(t.sh_yi, 0) + ' 亿 ／ ' + num(t.sz_yi, 0) + ' 亿</div>' +
      '<div class="d muted">' + esc(shortD(t.prev_date)) + ' 同日收盘 ' + num((t.prev_total || 0) / 1e8, 0) + ' 亿（' + signed(t.diff_pct) + '%）</div></div></div>' +
      (t.intraday_note ? '<div class="src">' + esc(t.intraday_note) + ' ｜ ' + esc(t.source) + '</div>' : '<div class="src">' + esc(t.source) + '</div>');
  }
  function multiL2Card(s, B) {
    if (!s || s.miss || !(s.multi_l2 || []).length) return '';
    var l2n = ((s.counts || {}).L2 != null) ? ('/' + s.counts.L2) : '';
    return '<div class="rv-kpi acc" style="margin-top:var(--d-gap)"><div class="k">AMV 双轨 state=多 的 L2（' + s.multi_n + l2n +
      (isNil(s.multi_prev_n) ? '' : '，' + esc(shortD(s.prev_date)) + ' 为 ' + s.multi_prev_n) + '）</div>' +
      '<div class="rv-legend" style="margin-top:4px">' + s.multi_l2.map(function (n) {
        return '<span><i style="background:var(--up-solid)"></i>' + esc(n) + '</span>'; }).join('') + '</div>' +
      '<div class="src">此计数 = 双轨确认态（路径依赖），与三层传导的 <b>截面</b> L2 占比是两个口径、不可直接比数（数值见三层传导卡）｜ ' + esc(s.md_multi_note) + '</div></div>';
  }
  function selfCheck(D) {
    /* 数据新鲜度清单由服务端装配提供（D.meta.freshness，实际读取核对）；缺口=MD 七节原文 */
    var fr = (D.meta && D.meta.freshness) || [];
    return '<div class="rv-cols rv-cols-2">' + card('缺口与时效风险', gapList(D.gaps || [], D.gaps_note)) +
      card('数据新鲜度（已核对）', '<div class="rv-note" style="display:flex;flex-direction:column;gap:4px">' +
        (fr.length ? fr.map(function (x) { return '<span>' + esc(x) + '</span>'; }).join('')
                   : '<span>（清单缺失）</span>') + '</div>') + '</div>';
  }
  function caliberFoot(D) {
    return card('口径脚注', '<div class="rv-note" style="display:flex;flex-direction:column;gap:4px">' + [
      D.head.caliber || '涨跌家数 = eltdx 880005；涨停 = hithink 全口径（与 sector_ladder 一致）；板块三口径不混用：pct=指数涨跌（价）｜amv_pct=AMV 环比（价格×换手合成量，非资金）｜Δw=AMV 份额迁移（活跃度相对变化，非资金）',
      '执行备注：' + (D.head.exec_note || '—'),
    ].map(function (x) { return '<span>· ' + esc(x) + '</span>'; }).join('') + '</div>');
  }

  /* ================= 结论带（两档共用） =================
   * 2026-10-21 主人定：首屏主次 🚨 次日方向 > 🎯 一句话 > 📌 三件事；
   * 整块属「判断区」，底色跟随面板主题（--card），只用橙竖条 + 字重区分。 */
  function heroBlock(D) {
    var H = D.head || {};
    return '<div class="rv-hero">' +
      '<div class="rv-hero-date"><b>' + esc(H.date) + '</b><span>' + esc(H.weekday) + '</span>' +
      (H.exec_note ? '<span class="rv-badge none">' + esc(H.exec_note) + '</span>' : '') + '</div>' +
      '<div class="rv-hero-title">' + esc(H.title) + '</div>' +
      '<div class="rv-hero-next"><span class="rv-tag">🚨 次日方向</span>' + esc(H.next) + '</div>' +
      '<div class="rv-hero-one"><span class="rv-tag">🎯 一句话</span>' + esc(H.one) + '</div>' +
      '<div class="rv-three"><div class="rv-lad-cap">📌 三件事</div>' +
      '<ol>' + (H.three || []).map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('') + '</ol></div>' +
      keyNums(H.key_nums) +
      (H.sector_line ? '<div class="rv-hero-sec"><span class="rv-tag">🧭 板块方向</span>' + esc(H.sector_line) + '</div>' : '') +
      '</div>';
  }
  /* 段标题脚注：数据驱动（源文件 basename / asof） */
  var ladderTag = function (L) { return 'sector_ladder' + (L && L.date ? '_' + String(L.date).replace(/-/g, '') : ''); };
  var anomalyTag = function (A) { return 'sector_anomaly' + (A && A.date ? '_' + String(A.date).replace(/-/g, '') : ''); };

  /* ================= 简报档（默认）· 首屏三层 + 每图一句 =================
   * 2026-11-08 主人定：首屏只放三层——结论带（🚨🎯📌）→ 关键数（≤6）→ 板块方向一句；
   * 其余全部收进各节「全窗明细」折叠（不删内容，只降层级）；一个图配一句结论，
   * 图给形态、话给判断，不允许只出图不出话。 */
  function renderBrief(D) {
    var S = D.sentiment, Q = D.md_quotes || {}, out = [heroBlock(D)];
    var L = (D.head || {}).lines || {};
    var prim = (Q.rows || []).filter(function (r) { return r.primary !== false; });
    var q41 = qBySub(Q, '四', '4.1');

    /* ① 大盘：判断 → AMV 卡（带一句） → 仓位上限 → 4 关键指数（带一句） */
    out.push(sec('大盘', '复大盘 · 定仓位', 'AMV 多空 / 仓位上限 / 关键指数',
      judgeBlock(Q.who + ' · ' + qWho(Q, '〇'), qText(Q, '〇')) +
      '<div class="rv-cols rv-cols-wide"><div>' + rvline(L.amv) + amvCard(D.amv, { detail: true }) + '</div>' +
      '<div>' + card('仓位上限（AMV 档位 × 情绪修正）', tempGauge(D.temp, { dims: false }), 'position_cap') + '</div></div>' +
      '<div style="margin-top:var(--d-gap)">' + rvline(L.index) + idxCards(D.index.rows, D.levels, { pick: BRIEF_IDX }) + '</div>' +
      fold('全窗明细：其余 4 指数 · 涨跌家数/涨停跌停 · 结构位 · 成交额 · 三层传导 · 仓位闸门',
        card('涨跌家数 · 涨停跌停', breadthBars(D.breadth), '880005 / 880006') +
        card('收盘全景 · 其余 4 指数（全A/上证/创业板/科创50 已在上方）', idxCards(D.index.rows, D.levels, { rest: BRIEF_IDX, levels: true }), D.index.source) +
        card('成交额（收盘定格）', turnoverCard(D.turnover)) +
        card('三层传导（多头占比）', transmission(D.breadth), 'amv_breadth') +
        gateBlock(D.gate))));

    /* ② 情绪：6 个指标数字原地完整（涨停/跌停/回封率/高度/首板溢价/涨跌家数） */
    out.push(sec('情绪', '情绪 · 赚钱效应', '阶段 + 涨停 / 跌停 / 回封率 / 高度 / 首板溢价 / 涨跌家数',
      rvline(L.sentiment) +
      sentimentBlock(S, { full: false }) +
      fold('全窗明细：补充指标（2板+/晋级率/炸板率） · 情绪序列图 · 退潮四条核对 · 次日观察点',
        sentimentBlock(S, { full: true, extras: true }))));

    /* ③ 板块：一/二两节判断 + 方向四块（六格产物）；涨跌榜等图进折叠 */
    var sec0 = D.sector || {};
    var sectorBody = (!sec0.miss)
      ? ('<div class="rv-verdict">' + (sec0.verdict || []).map(function (v2) {
          return '<div class="rv-vd"><b>' + esc(v2.t) + '</b><p>' + esc(v2.d) + '</p></div>'; }).join('') + '</div>' +
        sectorDirection(sec0))
      : missCard('复板块 · 定方向', sec0.miss || 'sector_temp 缺失');
    out.push(sec('板块', '复板块 · 定方向', '六格方向（强共振/共振流出/涨停集中/持续吸金）+ AMV 板块温度',
      judgeBlock(Q.who + ' · ' + qWho(Q, '一'), qText(Q, '一')) +
      judgeBlock(Q.who + ' · ' + qWho(Q, '二'), qText(Q, '二')) +
      sectorBody +
      fold('全窗明细：领涨/领跌 TOP10 · AMV 份额迁移 TOP/BOTTOM8 · AMV 环比 TOP/BOTTOM8 · 多头板块 · 涨停梯度阶梯 · 异动结论',
        rvline(L.sector_pct) +
        '<div class="rv-cols rv-cols-2">' +
        card('领涨 TOP10（板块指数涨跌 %）', sectorBars(sec0.top, 'pct', { n: 10, cap: 'chip=AMV 双轨态；轨中线=0，条长=相对本组最大值；右侧=板块指数当日涨跌 %（价维度）' }), 'sector_temp · L2 · pct=THS 板块指数当日涨跌') +
        card('领跌 TOP10（板块指数涨跌 %）', sectorBars(sec0.bottom, 'pct', { n: 10 }), 'sector_temp · L2 · pct=THS 板块指数当日涨跌') + '</div>' +
        rvline(L.sector_wd) +
        '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
        card('AMV 份额迁移 TOP8（权重Δ N=5，pp；活跃度相对变化，非资金）', sectorBars(sec0.add, 'wd')) +
        card('AMV 份额迁移 BOTTOM8（权重Δ N=5，pp；活跃度相对变化，非资金）', sectorBars(sec0.cut, 'wd')) + '</div>' +
        rvline(L.sector_amv) +
        '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
        card('AMV 环比 TOP8（价格×换手合成量，非资金）', sectorBars(sec0.amv_top, 'amv', { cap: 'amv_pct=AMV 环比 %（价格×换手合成量，非资金）；与涨跌幅榜口径不同，不可互比（§8.4）' }), 'sector_temp · L2') +
        card('AMV 环比 BOTTOM8（价格×换手合成量，非资金）', sectorBars(sec0.amv_bottom, 'amv'), 'sector_temp · L2') + '</div>' +
        multiL2Card(sec0, D.breadth) +
        '<div style="margin-top:var(--d-gap)">' + card('涨停梯度 · 阶梯图（前排 ' + num((D.ladder || {}).front, 0) + ' 塔 ／ 全市场涨停 ' + num((D.ladder || {}).total, 0) + '）', ladderSteps(D.ladder), ladderTag(D.ladder)) + '</div>' +
        '<div style="margin-top:var(--d-gap)">' + card('异动板块结论（价 × 钱）', anomalyNotes(D.anomaly), anomalyTag(D.anomaly)) + '</div>')));

    /* ④ 持仓：两本账并排（实盘 / 纸面），不合并、不互比 */
    out.push(sec('个股', '复个股 · 持仓（两本账）', '实盘 real_account.json ｜ 纸面 paper_account.json · 分开显示',
      judgeBlock(Q.who + ' · ' + qWho(Q, '四'), qText(Q, '四')) +
      rvline(L.books) +
      posCards(D.positions, { closed: false }) +
      fold('全窗明细：实盘已平仓明细 · 4.1 参与通道判断 · 仓位闸门 · 风险提示',
        posCards(D.positions, { closed: true }) +
        (q41 ? judgeBlock(Q.who + ' · ' + headOf(q41.sub), q41.text) : '') +
        gateBlock(D.gate))));

    /* ⑤ 次日：五节判断 + 盯盘重点 + 六节判断 + 情景 */
    out.push(sec('次日', '明日 · 盯盘与情景-应对', (D.tomorrow || {}).date || '',
      judgeBlock(Q.who + ' · ' + qWho(Q, '五'), qText(Q, '五')) +
      '<div class="rv-cols rv-cols-wide"><div>' + card('盯盘重点（按优先级）', prioList(D.tomorrow, { detail: true })) + '</div>' +
      '<div>' + card('情景-应对（MD 六节）', judgeBlock(Q.who + ' · ' + qWho(Q, '六'), qText(Q, '六')) + scenarioCards(D.scenarios, { open: ['情景'] })) + '</div></div>' +
      fold('全窗明细：消息面全表（含 MD 三节判断） · 驱动归因 · 收尾自查缺口 · 口径脚注',
        '<div class="rv-cols rv-cols-2">' +
        card('消息面（' + (D.news.asof_pre || 'MD 三节') + '）', judgeBlock(Q.who + ' · ' + qWho(Q, '三'), qText(Q, '三')) + newsList(D.news.pre, 'pre'), D.news.pre_source || ('news_snapshot' + String(D.head.date || '').replace(/-/g, ''))) +
        card('盘后增量（' + (D.news.asof_inc || '—') + '）', newsList(D.news.inc, 'inc', D.news.inc_miss), 'news_increment 落盘件') + '</div>' +
        '<div style="margin-top:var(--d-gap)">' + card('驱动归因（含增量）+ 次日净效果', driverBlock(D.news.driver, { full: true })) + '</div>' +
        '<div style="margin-top:var(--d-gap)">' + selfCheck(D) + '</div>' +
        caliberFoot(D))));

    /* ⑥ 全窗明细总折叠：三问 / 每节判断 / 假设台账 / 六格摘要（首屏不占位，内容不删） */
    out.push('<details class="rv-fold rv-fold-all"><summary>全窗明细 · 三问（问题/答案/证据） · 每节判断（' + prim.length +
      ' 条） · 假设台账 · 六格摘要（chips + 依据 + 动作）</summary><div class="rv-fold-b">' +
      '<div style="display:flex;flex-direction:column;gap:var(--d-gap)">' +
      card('今日三问 · 答案与证据', questionsBlock(D.questions), (D.questions || {}).source || '') +
      card('每节判断（' + prim.length + ' 条）', judgeBand(Q), 'MD 原文，未改写') +
      card('假设台账', ledgerBlock(D.ledger), '当日核销 / 当日新增待验') +
      card('六格摘要', sixBrief(D.six), '与「六格」视图同源') +
      '</div></div></details>');
    return '<div class="rv-root">' + out.join('') + '</div>';
  }

  /* ================= 完整档（= 原全展开 − 四象散点 − 资金去向） ================= */
  function renderFull(D) {
    var q = D.md_quotes, out = [heroBlock(D)];
    out.push(sec('01', '复大盘 · 定仓位', 'AMV 双轨 / 仓位上限（温度已退役） / 宽度量能 / 指数卡片',
      judgeBlock(q.who + ' · 大盘节', q.s0) +
      '<div class="rv-cols rv-cols-2">' +
      card('AMV 大盘双轨', amvCard(D.amv, { detail: true })) +
      card('仓位上限（AMV 档位 × 情绪修正）', tempGauge(D.temp, { dims: true }), 'position_cap') + '</div>' +
      '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
      card('涨跌家数 · 涨跌停', breadthBars(D.breadth, { detail: true }), '880005 / 880006') +
      card('成交额（收盘定格）', turnoverCard(D.turnover)) +
      card('三层传导（多头占比）', transmission(D.breadth), 'amv_breadth') + '</div>' +
      '<div style="margin-top:var(--d-gap)">' + card('收盘全景 · 指数卡片网格', idxCards(D.index.rows, D.levels, { levels: true }), D.index.source) + '</div>'));
    out.push(sec('02', '消息面与驱动', '盘前快照 → 盘面实测 → 判定 ｜ 盘后增量 → 次日影响',
      judgeBlock(q.who + ' · ' + qWho(q, '三'), qText(q, '三')) +
      '<div class="rv-cols rv-cols-2">' +
      card('盘前消息面（' + (D.news.asof_pre || '—') + '）', newsList(D.news.pre, 'pre'), 'news_snapshot' + String(D.head.date || '').replace(/-/g, '')) +
      card('盘后增量（' + (D.news.asof_inc || '—') + '）', newsList(D.news.inc, 'inc'), 'news_increment 落盘件') + '</div>' +
      '<div style="margin-top:var(--d-gap)">' + card('驱动归因（含增量）+ 次日净效果', driverBlock(D.news.driver, { full: true })) + '</div>'));
    out.push(sec('03', '复板块 · 定方向', '六格方向 + AMV 板块温度 / THS 口径：前排 · 涨停梯度 · 异动',
      judgeBlock(q.who + ' · ' + qWho(q, '二'), qText(q, '二')) +
      (D.sector && !D.sector.miss ? sectorDirection(D.sector) + ('<div class="rv-cols rv-cols-2">' +
      card('领涨 TOP10（板块指数涨跌 %）', sectorBars(D.sector.top, 'pct', { cap: 'chip=AMV 双轨态；轨中线=0，条长=相对本组最大值；右侧=板块指数当日涨跌 %（价维度，源 board_flow.pct）' }), 'sector_temp · L2') +
      card('领跌 BOTTOM10（板块指数涨跌 %）', sectorBars(D.sector.bottom, 'pct'), 'sector_temp · L2') + '</div>' +
      '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
      card('AMV 份额迁移 TOP8（权重Δ N=5，pp；活跃度相对变化，非资金）', sectorBars(D.sector.add, 'wd')) +
      card('AMV 份额迁移 BOTTOM8（权重Δ N=5，pp；活跃度相对变化，非资金）', sectorBars(D.sector.cut, 'wd')) + '</div>' +
      '<div class="rv-cols rv-cols-2" style="margin-top:var(--d-gap)">' +
      card('AMV 环比 TOP8（价格×换手合成量，非资金）', sectorBars(D.sector.amv_top, 'amv', { cap: 'amv_pct=AMV 环比 %（价格×换手合成量，非资金）；与涨跌幅榜口径不同，不可互比（§8.4）' }), 'sector_temp · L2') +
      card('AMV 环比 BOTTOM8（价格×换手合成量，非资金）', sectorBars(D.sector.amv_bottom, 'amv'), 'sector_temp · L2') + '</div>') : missCard('复板块 · 定方向', (D.sector || {}).miss || 'sector_temp 缺失')) +
      multiL2Card(D.sector, D.breadth) +
      '<div style="margin-top:var(--d-gap)">' + card('涨停梯度 · 阶梯图（前排 ' + num((D.ladder || {}).front, 0) + ' 塔 ／ 全市场涨停 ' + num((D.ladder || {}).total, 0) + '）', ladderSteps(D.ladder), ladderTag(D.ladder)) + '</div>' +
      '<div style="margin-top:var(--d-gap)">' + card('异动板块结论（价 × 钱）', anomalyNotes(D.anomaly), anomalyTag(D.anomaly)) + '</div>'));
    out.push(sec('04', '情绪 · 赚钱效应', '阶段徽标 + 指标卡 + 序列小图 + 退潮四条核对',
      sentimentBlock(D.sentiment, { full: true })));
    out.push(sec('05', '复个股 · 持仓 + 准备买', '每票一卡（距锚进度条）+ 账户带 + 闸门',
      judgeBlock(q.who + ' · ' + qWho(q, '四'), qText(q, '四')) +
      posCards(D.positions, { closed: true }) + '<div style="margin-top:var(--d-gap)">' + gateBlock(D.gate) + '</div>'));
    out.push(sec('06', '明日盯盘重点', '按优先级排序；左侧色块=处置紧迫度',
      judgeBlock(q.who + ' · ' + qWho(q, '五'), qText(q, '五')) + prioList(D.tomorrow, { detail: true })));
    out.push(sec('07', '情景-应对', '双栏卡：情景/触发 → 应对（MD 六节四列表）',
      judgeBlock(q.who + ' · ' + qWho(q, '六'), qText(q, '六')) + scenarioCards(D.scenarios, { detail: true })));
    out.push(sec('08', '判断全文 / 三问 / 台账 / 六格摘要', '首屏判断层的完整展开',
      questionsBlock(D.questions) + judgeBand(q) + ledgerBlock(D.ledger) + sixBrief(D.six)));
    out.push(sec('09', '收尾自查 · 缺口', '缺数/缺失项显式标注，不留空白', selfCheck(D) + '<div style="margin-top:var(--d-gap)">' + caliberFoot(D) + '</div>'));
    return '<div class="rv-root">' + out.join('') + '</div>';
  }

  /* ================= 渲染入口（两档） =================
   * 新增组件样式随库注入（旧页与 v2 卡同源，不靠宿主页 CSS 补齐） */
  var EXTRA_CSS_ID = 'rv-chart-extra-css';
  var EXTRA_CSS = [
    '.rv-knums{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px;border-top:1px solid var(--line-soft);padding-top:8px}',
    '.rv-knum{display:flex;flex-direction:column;gap:1px;padding:4px 8px;border-radius:var(--radius-sm);background:var(--card2)}',
    '.rv-knum .kl{font-size:0.625rem;color:var(--dim);letter-spacing:.03em}',
    '.rv-knum .kv{font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.9375rem;color:var(--fg-strong);line-height:1.25}',
    '.rv-knum .kd{font-size:0.625rem;color:var(--dim);font-family:var(--font-num)}',
    '.rv-hero-sec{margin-top:8px;padding-top:8px;border-top:1px solid var(--line-soft);font-size:0.8125rem;line-height:1.7;color:var(--fg)}',
    '.rv-hero-sec .rv-tag{margin-right:6px}',
    '.rv-line{font-size:0.75rem;line-height:1.6;color:var(--fg);background:var(--card2);border-left:3px solid var(--accent-solid);border-radius:0 var(--radius-sm) var(--radius-sm) 0;padding:4px 8px;margin-bottom:6px}',
    '.rv-dirs{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:8px}',
    '.rv-dir{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);padding:8px var(--d-pad-sm);display:flex;flex-direction:column;gap:5px}',
    '.rv-dir-hd{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}',
    '.rv-dir-hd b{font-size:0.8125rem;color:var(--fg-strong)}',
    '.rv-dir-chips{display:flex;flex-wrap:wrap;gap:4px}',
    '.rv-dir-chip{font-size:0.6875rem;padding:1px 7px;border-radius:var(--radius-pill);background:var(--card2);border:var(--border-w) var(--border-style) var(--line-soft);color:var(--fg)}',
    '.rv-dir-chip em{font-style:normal;color:var(--dim);margin-left:4px;font-family:var(--font-num)}',
    '.rv-dir-meta{font-size:0.6875rem;color:var(--accent);font-family:var(--font-num)}',
    '.rv-dir-act{font-size:0.75rem;line-height:1.65;color:var(--fg-strong);border-top:1px dashed var(--line-soft);padding-top:5px}',
    '.rv-dir-act .lb{font-size:0.6rem;font-weight:700;color:var(--warn-ink);margin-right:4px}',
    '.rv-book{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-left:3px solid var(--accent-solid);border-radius:var(--radius-md);padding:8px var(--d-pad-sm);display:flex;flex-direction:column;gap:6px}',
    '.rv-book-hd{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}',
    '.rv-book-hd b{font-size:0.9375rem;color:var(--fg-strong)}',
    '.rv-book-src{font-size:0.625rem;font-family:var(--font-mono);color:var(--dim)}',
    '.rv-book-nums{display:flex;flex-wrap:wrap;gap:4px 16px;align-items:baseline}',
    '.rv-book-kv{display:flex;align-items:baseline;gap:4px;font-size:0.6875rem;color:var(--dim)}',
    '.rv-book-kv b{font-family:var(--font-num);font-variant-numeric:tabular-nums;font-size:0.875rem;color:var(--fg-strong)}',
    '.rv-book-kv b.up{color:var(--up)}',
    '.rv-book-kv b.down{color:var(--down)}',
    '.rv-degraded{margin-top:6px;font-size:0.6875rem;line-height:1.6;color:var(--warn-ink);background:var(--card2);border:1px dashed var(--line-soft);border-radius:var(--radius-sm);padding:5px 8px}',
    '.rv-closed{margin-top:8px;font-size:0.6875rem}',
    '.rv-cl-hd{font-size:0.6875rem;font-weight:700;color:var(--dim);margin-bottom:4px}',
    '.rv-cl-row{display:grid;grid-template-columns:5em 1.6fr 5em 5em 5em 6em 9em;gap:4px;padding:3px 0;border-top:1px dashed var(--line-soft);align-items:baseline}',
    '.rv-cl-row.hd{color:var(--dim);font-weight:700;border-top:0}',
    '.rv-cl-row span{font-family:var(--font-num);font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.rv-cap-hd{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}',
    '.rv-cap-num{font-family:var(--font-num);font-size:1.5rem;font-weight:700;color:var(--warn-ink);line-height:1.1}',
    '.rv-cap-lab{font-size:0.75rem;color:var(--dim)}',
    '.rv-cap-factors{display:flex;flex-direction:column;gap:3px;margin-top:4px}',
    '.rv-cap-f{display:flex;align-items:baseline;gap:6px;font-size:0.6875rem;color:var(--dim)}',
    '.rv-cap-f.on{color:var(--fg)}',
    '.rv-cap-f span:first-child{flex:1;min-width:0}',
    '.rv-fold-all{margin-top:var(--d-gap)}',
    '.rv-jband{display:flex;flex-direction:column;gap:8px}',
    '.rv-jrow{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-left:3px solid var(--judge-bar);border-radius:0 var(--radius-md) var(--radius-md) 0;padding:8px var(--d-pad-sm)}',
    '.rv-jhd{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap;margin-bottom:3px}',
    '.rv-jsec{font-size:0.6875rem;font-weight:700;color:var(--judge-chip-ink);background:var(--judge-chip);padding:0 6px;border-radius:var(--radius-pill)}',
    '.rv-jt{font-size:0.72rem;color:var(--dim)}',
    '.rv-jtx{font-size:0.8125rem;line-height:1.75;color:var(--fg-strong)}',
    '.rv-clamp2{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}',
    '.rv-clamp3{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}',
    '.rv-jdet{margin-top:2px}',
    '.rv-jdet summary{cursor:pointer;font-size:0.66rem;color:var(--accent);list-style:none}',
    '.rv-jdet summary::-webkit-details-marker{display:none}',
    '.rv-jdet summary::before{content:"▸ "}',
    '.rv-jdet[open] summary::before{content:"▾ "}',
    '.rv-jfull{font-size:0.8125rem;line-height:1.75;color:var(--fg);margin-top:4px}',
    '.rv-qa{display:flex;flex-direction:column;gap:6px}',
    '.rv-qarow{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-radius:var(--radius-md);padding:7px var(--d-pad-sm);display:grid;grid-template-columns:1.05fr 1.25fr 1fr auto;gap:4px 10px;align-items:start}',
    '.rv-qaq{font-size:0.75rem;color:var(--fg-strong);font-weight:600;line-height:1.6}',
    '.rv-qaq .no{display:inline-block;min-width:14px;margin-right:4px;color:var(--dim);font-family:var(--font-num)}',
    '.rv-qaa{font-size:0.75rem;color:var(--fg);line-height:1.6}',
    '.rv-qae{font-size:0.6875rem;color:var(--dim);line-height:1.6}',
    '.rv-qae .lb{color:var(--accent);font-weight:700;margin-right:4px}',
    '@media (max-width:900px){.rv-qarow{grid-template-columns:1fr}}',
    '.rv-led{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}',
    '.rv-led-hd{font-size:0.6875rem;font-weight:700;color:var(--dim);margin-bottom:4px}',
    '.rv-led-row{display:flex;gap:6px;align-items:flex-start;padding:4px 0;border-top:1px dashed var(--line-soft)}',
    '.rv-led-b b{font-size:0.75rem;color:var(--fg-strong);font-weight:600}',
    '@media (max-width:720px){.rv-led{grid-template-columns:1fr}}',
    '.rv-sixsum{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}',
    '.rv-sixsum-card{background:var(--card);border:var(--border-w) var(--border-style) var(--border-color);border-left:3px solid var(--accent-solid);border-radius:var(--radius-md);padding:7px var(--d-pad-sm);display:flex;flex-direction:column;gap:5px}',
    '.rv-sixsum-hd{display:flex;align-items:baseline;gap:6px}',
    '.rv-sixsum-hd b{font-size:0.78rem;color:var(--fg-strong)}',
    '.rv-sixsum-chips{display:flex;flex-wrap:wrap;gap:4px}',
    '.rv-sixsum-chip{font-size:0.66rem;padding:0 6px;border-radius:var(--radius-pill);background:var(--card2);color:var(--fg);border:var(--border-w) var(--border-style) var(--line-soft)}',
    '.rv-sixsum-chip em{font-style:normal;color:var(--dim);margin-left:3px}',
    '.rv-sixsum-act{font-size:0.7rem;line-height:1.55;color:var(--fg);border-top:1px solid var(--line-soft);padding-top:4px}',
    '.rv-sixsum-act .lb{font-size:0.6rem;font-weight:700;color:var(--warn-ink);margin-right:4px}',
    '@media (max-width:900px){.rv-sixsum{grid-template-columns:repeat(2,minmax(0,1fr))}}',
    '.rv-psrc{font-size:0.6rem;font-family:var(--font-mono);color:var(--dim);border:1px solid var(--line-soft);border-radius:var(--radius-pill);padding:0 5px}',
    '.rv-acct-manual{background:var(--card2);border-left:3px solid var(--warn-solid);padding:4px var(--d-pad-sm);border-radius:var(--radius-sm);flex-wrap:wrap}'
  ].join('\n');
  function ensureCss() {
    if (typeof document === 'undefined') return;
    if (document.getElementById(EXTRA_CSS_ID)) return;
    var s = document.createElement('style');
    s.id = EXTRA_CSS_ID;
    s.textContent = EXTRA_CSS;
    document.head.appendChild(s);
  }
  var MODE = { cur: 'brief' };
  function render(D, mount, mode) {
    ensureCss();
    if (mode) MODE.cur = mode;
    mount.innerHTML = MODE.cur === 'full' ? renderFull(D) : renderBrief(D);
    return MODE.cur;
  }
  function setMode(m, D, mount) { MODE.cur = m; return render(D, mount); }

  global.RVC = { idxCards: idxCards, breadthBars: breadthBars, amvCard: amvCard, tempGauge: tempGauge,
    sectorBars: sectorBars, ladderSteps: ladderSteps, transmission: transmission, sentimentBlock: sentimentBlock,
    newsList: newsList, driverBlock: driverBlock, anomalyNotes: anomalyNotes, posCards: posCards, gateBlock: gateBlock,
    scenarioCards: scenarioCards, prioList: prioList, gapList: gapList, turnoverCard: turnoverCard,
    multiL2Card: multiL2Card, selfCheck: selfCheck, caliberFoot: caliberFoot, heroBlock: heroBlock,
    renderBrief: renderBrief, renderFull: renderFull, render: render, setMode: setMode, MODE: MODE,
    _fmt: { num: num, th: th, signed: signed, sgth: sgth, esc: esc, cls: cls, fold: fold, card: card, sec: sec } };
})(window);
