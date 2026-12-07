# -*- coding: utf-8 -*-
"""review/paper.py · 复盘纸面管线（旧 8800 api_review_md(paper=1) 的插件侧移植）

职责
    把一份被选中的复盘 Markdown 走 **report-builder v2 完整管线** 渲染成纸面载荷：
    报头（masthead）/ 速览带 / 十节节奏 / 涨跌芯片 / 暖白纸面，并派生一份**作用域版**
    report.css（只在 `#panel-review .rv-paper` 内生效，不污染面板其它 Tab）。

迁移说明（任务书 docs/task_paper_4_8.md，2026-10-24）
    本文件是旧仓 engine/server.py 纸面段的插件侧移植，**逐行照抄**、只改依赖注入：
    · CSS 作用域化六件套（_strip_css_comments / _iter_css_rules / _split_selectors /
      _scope_selectors / _scope_css / _css_escaped_scope）—— 逐字保留（旧端 1391-1538）；
    · _paper_scope_css 的 CSS 路径：旧端从 md2html 模块同目录推导，本版**固定**指向
      ~/.hanako/skills/report-builder/report.css（唯一源，只读、不复制进插件）。
      缓存口径不变：按 (mtime_ns, size) 派生缓存，变更即重算；
    · md2html 不再动态 import skill 目录，改用同目录冻结副本（render.py::_md2html()
      已按文件路径加载 md2html.py，此处复用，不重复造轮子）。

降级语义（与旧端一致，只在一处实现）
    · 渲染异常（MD 读不到 / md2html 不可用 / 纸面管线未产出 masthead+doc / CSS 派生失败）
      → **抛 RuntimeError**，由 source.render_cached 统一捕获：有历史成功内容就回退并标
      degraded=True，没有就返回 html=None；绝不裸 500。
    · 「css is None 且未 degraded」的静默伪成功防御层在 backend.py 的 paper 分支里
      （旧端 server.py:1907-1912 同款），本文件只负责如实产出/缺失 css 字段。

数据源与口径
    · MD：source.pick_latest 选中的唯一事实源（与 v6 路径同一份文件）。
    · CSS：~/.hanako/skills/report-builder/report.css（唯一源，只读）。
    · 图表：纸面用 MD 内联 SVG（charts/*.svg，白底深字），保留 figure.chart 结构；
      面板深色图两键置 None（与旧端 _paper_review_renderer 同）。
    · 展示层变换：复盘 2.1「前排/退潮」两表 → 单表双栏（_merge_sector_front_back），
      只改已生成 HTML，不动 MD 内容源、不动 report.css。

契约
    零写盘、无 sqlite3 / xtquant / common / core import、GET-only（tools/cutover_gate.py
    静态扫描口径）；只 open(..., encoding="utf-8") 读 MD 与 CSS。

上下游
    上游：app/plugins/review/backend.py::/api/review.md?paper=1 → source.render_cached
          （缓存维度 theme="paper"，与 v6 主题绝不互污染）。
    下游：旧前端 engine/web/index.html 复盘 Tab（.rv-paper 容器承载 masthead + 正文 + 派生 CSS）。
"""

from __future__ import annotations

import hashlib
import html as _html_mod
import importlib
import importlib.util
import os
import re
import sys

# report.css 唯一源（决策 1：不复制进插件目录，与旧端读同一份文件）
REPORT_CSS_PATH = os.path.join(os.path.expanduser("~"), ".hanako", "skills",
                               "report-builder", "report.css")

_PAPER_SCOPE = "#panel-review .rv-paper"

# 面板兼容垫片（自动生成，非 report.css 副本；只在纸面作用域内生效）
#   ① 面板全局 `header{display:flex}` 会命中纸面 <header class="masthead"> → 复位块级
#   ② 面板全局 `section{display:none}`（Tab 切换机制）会命中纸面 <section class="sec"> → 复位可见
#   ③ report.css 只有 `figure.chart img{...}`，内联 SVG 后无 img → 补 figure.chart svg
#      （流式 width:100% + 可读下限 min-width:var(--chart-min)，与 img 规则同口径）
#   ④ 2026-10-10 主人反馈「元素长度参差不齐」→ 面板侧统一正文栏宽：
#      report.css 原版 正文限 --read(46em)、表格通栏、.sec--major margin:-22px → 三套右边界。
#      面板只改展示层（不动 report.css 唯一源）：定一栏宽 --rv-col，正文/表格/卡片/引用块
#      全按同宽同左边缘对齐；.sec--major 去外扩（背景带不再比内容宽）。--rv-col 可改这一处。
#      另补 前排/退潮 合并表的分隔样式（见 _merge_sector_front_back，服务端 HTML 变换）。
#   ⑤⑥⑦ 2026-11-08 主人指出「结论带被埋 + 三段宽度对不齐」后补：结论带升第一视觉层、
#      整纸定宽居中（三段同宽）、文首元信息降第三层。详见各节注释。
_PAPER_SHIELD = (
    "\n/* ===== 面板兼容垫片（自动生成，非 report.css 副本）===== */\n"
    "%(s)s header.masthead{ display:block; margin:0; }\n"
    "%(s)s section{ display:block; }\n"
    "%(s)s figure.chart svg{ display:block; width:100%%; height:auto; max-width:100%%;"
    " min-width:var(--chart-min); margin:0 auto; }\n"
    # ④ 统一栏宽（2026-11-23 主人反馈原 72rem 过宽 → 收敛至黄金精读栏宽 56rem ≈ 896px，
    #   约 55 字/行；常规屏铺满，宽屏居中不散漫，KPI 5 格/六格 2 列/散点图/7 列表均刚好舒展）。
    "%(s)s .doc{ --rv-col: min(100%%, 56rem); }\n"
    "%(s)s .doc p, %(s)s .doc li, %(s)s .doc dd,\n"
    "%(s)s .doc blockquote, %(s)s .doc .quote, %(s)s .doc .takeaway, %(s)s .doc .alert,\n"
    "%(s)s .doc .keycard, %(s)s .doc .warning, %(s)s .doc .highlight, %(s)s .doc .bi dd,\n"
    "%(s)s .doc h1, %(s)s .doc h2, %(s)s .doc h3, %(s)s .doc h4, %(s)s .doc hr, %(s)s .doc .sec-h,\n"
    "%(s)s .doc .table-wrapper, %(s)s .doc .tbl, %(s)s .doc figure.chart, %(s)s .doc .rv-chart{\n"
    "  max-width: var(--rv-col); }\n"
    # .sec--major 去掉白底外扩和空盒阴影（旧版底部出现空框），改以双线+实心节号区分重节
    "%(s)s .sec{ padding: 20px 0 6px; }\n"
    "%(s)s .sec.sec--major{ background: transparent; box-shadow: none; margin: 0;"
    " padding: 22px 0 8px; border-top: 2px solid var(--rule-2); }\n"
    "%(s)s .sec-h{ margin: 0 0 11px; }\n"
    "%(s)s .s-t{ font-size: 18px; }\n"
    "%(s)s .sec--major .s-t{ font-size: 19px; }\n"
    "%(s)s h3{ margin: 18px 0 8px; font-size: 15px; }\n"
    "%(s)s p{ margin: 7px 0; line-height: 1.72; }\n"
    "%(s)s ul, %(s)s ol{ margin: 7px 0 8px 2px; }\n"
    "%(s)s hr{ margin: 20px 0; }\n"
    # 报头与速览带微收紧凑，适配 56rem 栏宽
    "%(s)s .mh-band{ padding: 18px var(--pad-x) 16px; }\n"
    "%(s)s .mh-title{ font-size: 23px; margin-top: 10px; }\n"
    "%(s)s .mh-foot{ margin-top: 8px; }\n"
    "%(s)s .brief{ padding: 13px var(--pad-x) 14px; }\n"
    # 内联散点图/折线图（mdchart .rv-chart）在纸面上包干净暖白图框
    "%(s)s .doc .rv-chart{ background: var(--paper-2); border: 1px solid var(--rule);"
    " border-radius: 4px; padding: 12px 14px; margin: 14px 0 16px; }\n"
    # 前排/退潮 合并表：中缝分隔 + 双行表头（组行居中、字段行右缘对齐不变）
    "%(s)s table{ min-width: 0; font-size: 13px; }\n"
    "%(s)s thead th{ padding: 7px 10px; font-size: 12px; }\n"
    "%(s)s tbody td{ padding: 7px 10px; line-height: 1.56; }\n"
    "%(s)s table.rv-tb-merge{ min-width: 720px; font-size: 12.5px; }\n"
    "%(s)s table.rv-tb-merge .tb-divide{ border-left: 2px solid var(--rule-2); }\n"
    "%(s)s table.rv-tb-merge tr.tb-grp th{ text-align:center; font-size:12px; letter-spacing:.06em; }\n"
    "%(s)s table.rv-tb-merge th.tb-front{ color:#F2EFE9; background:var(--ink); }\n"
    "%(s)s table.rv-tb-merge th.tb-back{ color:#F2EFE9; background:#4A2E2C; }\n"
    "%(s)s table.rv-tb-merge td{ padding:5px 8px; line-height:1.45; }\n"
    # ⑤ 2026-11-08 主人口径：结论带（🎯/📌/🚨）是第一视觉层（🎯≥18 / 📌≥15.5 / 🚨≥16）
    "%(s)s .takeaway{ font-size:18px; line-height:1.72; padding:13px 18px;"
    " margin:0 0 10px; border-left-width:4px; border-radius:0 4px 4px 0; }\n"
    "%(s)s .keycard{ font-size:15.5px; line-height:1.74; padding:11px 16px;"
    " margin:0 0 10px; border-left-width:4px; border-radius:0 4px 4px 0; }\n"
    "%(s)s .alert{ font-size:16px; line-height:1.72; padding:11px 16px;"
    " margin:0 0 14px; border-left-width:4px; border-radius:0 4px 4px 0; }\n"
    "%(s)s .doc > .takeaway:first-child{ margin-top:16px; }\n"
    # ⑥ 三段同宽居中：纸宽 = 56rem + 两侧页边距（--pad-x），报头/速览带/正文像素级对齐
    "%(s)s .sheet{ max-width: calc(56rem + var(--pad-x) * 2);"
    " margin-left:auto; margin-right:auto; }\n"
    "%(s)s .brief .bi dd{ max-width: none; }\n"
    # ⑦ 文首元信息（数据时点/口径/降级项）收编进报头速览带末尾，第三层字号（≤12px 灰字）
    "%(s)s .brief .bi dt{ font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .brief .bi dd{ font-size:11.8px; line-height:1.56; color:var(--ink-3); }\n"
    "%(s)s .brief-notes{ grid-column: 1 / -1; margin-top: 2px; padding-top: 8px;"
    " border-top: 1px dotted var(--rule-2); font-size: 11.5px; line-height: 1.62;"
    " color: var(--ink-3); }\n"
    "%(s)s .brief-notes p{ margin: 0; }\n"
    "%(s)s .brief-notes p + p{ margin-top: 4px; }\n"
    # 元信息块本身（md2html 定级的 .meta）也可能留在正文中段（非首屏引用）——同口径小灰字
    "%(s)s .meta{ font-size:11.8px; line-height:1.6; color:var(--ink-3); margin:10px 0; }\n"
    "%(s)s .meta p{ margin: 0; }\n"
    # ⑧ 2026-11-23 主人委托（纸面视觉降噪 + 全局排版优化；所有新类用 rvp- 前缀防与旧 rv-* 撞名）：
    #   (1) 整页表头降噪：纯黑通栏 → 浅暖灰底 #F2EFE9 + 顶 2px 墨线
    "%(s)s table thead th{ background:#F2EFE9; color:var(--ink); border-top:2px solid var(--ink);"
    " border-bottom:1px solid var(--rule-2); font-weight:600; }\n"
    "%(s)s table.rv-tb-merge th.tb-front{ background:#FBEFEC; color:var(--up);"
    " border-top:2px solid var(--up); }\n"
    "%(s)s table.rv-tb-merge th.tb-back{ background:#EAF4EF; color:var(--down);"
    " border-top:2px solid var(--down); }\n"
    #   涨跌纯文字语义色（绝不给底色/边框，且用 rvp-up/rvp-dn 避开 frontend.js 的 .rv-pos 持仓卡）
    "%(s)s .rvp-up{ display:inline; background:transparent; border:none; padding:0; box-shadow:none;"
    " color:var(--up); font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-dn{ display:inline; background:transparent; border:none; padding:0; box-shadow:none;"
    " color:var(--down); font-variant-numeric:tabular-nums; }\n"
    #   表格状态小徽章（撤出/收紧/保持/命中/未命中/基准情景）
    "%(s)s .rvp-pill{ display:inline-block; font-size:11.5px; font-weight:600; line-height:1.45;"
    " padding:1px 7px; border-radius:3px; white-space:nowrap; }\n"
    "%(s)s .rvp-pill-red{ background:var(--up-bg); color:var(--up); }\n"
    "%(s)s .rvp-pill-green{ background:var(--down-bg); color:var(--down); }\n"
    "%(s)s .rvp-pill-gold{ background:#FBF5E6; color:var(--gold); }\n"
    "%(s)s .rvp-pill-gray{ background:var(--paper-3); color:var(--ink-3); }\n"
    "%(s)s tr.rvp-row-base{ background:#FDF8F3; }\n"
    "%(s)s tr.rvp-row-base td:first-child{ border-left:3px solid var(--accent); }\n"
    #   (2) 〇、关键数 → 5 格 KPI 仪表条（56rem 下刚好一排 5 格不落单）
    "%(s)s .rv-kpi-bar{ display:grid; grid-template-columns:repeat(auto-fit,minmax(156px,1fr));"
    " gap:8px; margin:12px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rv-kpi-item{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-radius:4px; padding:9px 10px; min-width:0; }\n"
    "%(s)s .rv-kpi-k{ font-size:11px; color:var(--ink-3); letter-spacing:.03em; line-height:1.35; }\n"
    "%(s)s .rv-kpi-v{ font-family:var(--mono); font-size:14.5px; font-weight:700; color:var(--ink);"
    " font-variant-numeric:tabular-nums; margin-top:3px; line-height:1.35; }\n"
    "%(s)s .rv-kpi-v .rv-kpi-tag{ font-size:11.5px; font-weight:600; margin-left:3px; }\n"
    "%(s)s .rv-kpi-s{ font-size:11.5px; color:var(--ink-3); margin-top:4px; line-height:1.45;"
    " font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rv-kpi-s strong{ font-weight:600; color:var(--ink-2); }\n"
    #   (3) 0.3 指数跷跷板 → 零轴双向涨跌条 + 折叠原表
    "%(s)s .rv-seesaw{ background:var(--paper-2); border:1px solid var(--rule-2);"
    " border-radius:4px; padding:11px 14px 10px; margin:12px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rv-ss-hd{ display:grid; grid-template-columns:218px minmax(0,1fr) 78px 104px;"
    " gap:10px; padding-bottom:6px; border-bottom:1px solid var(--rule); font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .rv-ss-hd span:nth-child(2){ text-align:center; }\n"
    "%(s)s .rv-ss-hd span:nth-child(3), %(s)s .rv-ss-hd span:nth-child(4){ text-align:right; }\n"
    "%(s)s .rv-ss-row{ display:grid; grid-template-columns:218px minmax(0,1fr) 78px 104px;"
    " gap:10px; align-items:center; padding:6px 0; border-bottom:1px dashed #ECE7DE; }\n"
    "%(s)s .rv-ss-row:last-of-type{ border-bottom:none; }\n"
    "%(s)s .rv-ss-nm{ display:flex; align-items:baseline; justify-content:space-between; gap:5px; min-width:0; }\n"
    "%(s)s .rv-ss-nm b{ font-size:13px; font-weight:600; color:var(--ink); white-space:nowrap; }\n"
    "%(s)s .rv-ss-nm small{ font-family:var(--mono); font-size:11px; color:var(--ink-3);"
    " font-variant-numeric:tabular-nums; white-space:nowrap; }\n"
    "%(s)s .rv-ss-nm small i{ font-style:normal; color:var(--ink-4); margin:0 2px; }\n"
    "%(s)s .rv-ss-flag{ display:inline-block; font-size:10.5px; padding:0 5px; border-radius:2px;"
    " background:#FBF5E6; color:var(--gold); margin-left:4px; font-weight:600; }\n"
    "%(s)s .rv-ss-track{ position:relative; height:14px; background:var(--paper-3); border-radius:2px; }\n"
    "%(s)s .rv-ss-track::before{ content:''; position:absolute; left:50%%; top:0; bottom:0;"
    " width:1px; background:var(--ink-4); }\n"
    "%(s)s .rv-ss-bar{ position:absolute; top:2px; bottom:2px; border-radius:2px; }\n"
    "%(s)s .rv-ss-bar.p{ left:50%%; background:var(--up); }\n"
    "%(s)s .rv-ss-bar.n{ right:50%%; background:var(--down); }\n"
    "%(s)s .rv-ss-pct{ font-family:var(--mono); font-size:12.5px; font-weight:700; text-align:right;"
    " font-variant-numeric:tabular-nums; padding:1px 6px; border-radius:2px; }\n"
    "%(s)s .rv-ss-pct.u{ background:var(--up-bg); color:var(--up); }\n"
    "%(s)s .rv-ss-pct.d{ background:var(--down-bg); color:var(--down); }\n"
    "%(s)s .rv-ss-pct.z{ background:var(--paper-3); color:var(--ink-3); }\n"
    "%(s)s .rv-ss-amp{ display:flex; align-items:center; justify-content:flex-end; gap:6px;"
    " font-family:var(--mono); font-size:11.5px; color:var(--ink-3); font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rv-ss-amp i{ display:inline-block; height:6px; background:var(--rule-2); border-radius:1px; }\n"
    "%(s)s .rv-fold-tbl{ margin-top:8px; padding-top:7px; border-top:1px solid var(--rule); }\n"
    "%(s)s .rv-fold-tbl > summary{ cursor:pointer; font-size:11.5px; color:var(--blue);"
    " list-style:none; user-select:none; }\n"
    "%(s)s .rv-fold-tbl > summary::-webkit-details-marker{ display:none; }\n"
    "%(s)s .rv-fold-tbl > summary::before{ content:'\\25B8 '; }\n"
    "%(s)s .rv-fold-tbl[open] > summary::before{ content:'\\25BE '; }\n"
    "%(s)s .rv-fold-tbl .table-wrapper{ margin:8px 0 2px; }\n"
    #   (4) 附录 A、六格判据与明细 → 2×3 纸面六格卡片 + 折叠明细
    "%(s)s .rv-psix{ margin:10px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rv-psix-grid{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px;"
    " align-items:start; }\n"
    "%(s)s .rv-psix-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--blue); border-radius:4px; padding:10px 12px;"
    " display:flex; flex-direction:column; gap:6px; min-width:0; }\n"
    "%(s)s .rv-psix-card.c-up{ border-left-color:var(--up); }\n"
    "%(s)s .rv-psix-card.c-dn{ border-left-color:var(--down); }\n"
    "%(s)s .rv-psix-card.c-warn{ border-left-color:#B07A1E; }\n"
    "%(s)s .rv-psix-card.c-blue{ border-left-color:var(--blue); }\n"
    "%(s)s .rv-psix-top{ display:flex; align-items:baseline; gap:7px; flex-wrap:wrap; }\n"
    "%(s)s .rv-psix-no{ font-family:var(--mono); font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .rv-psix-top b{ font-size:13.5px; font-weight:700; color:var(--ink); }\n"
    "%(s)s .rv-psix-cnt{ margin-left:auto; font-family:var(--mono); font-size:11px; padding:1px 7px;"
    " border-radius:2px; background:var(--paper-3); color:var(--ink-2); }\n"
    "%(s)s .rv-psix-chips{ display:flex; flex-wrap:wrap; gap:5px; }\n"
    "%(s)s .rv-psix-chip{ display:inline-flex; align-items:center; gap:4px; font-size:12px;"
    " padding:2px 7px; border-radius:3px; background:var(--paper); border:1px solid var(--rule);"
    " color:var(--ink); white-space:nowrap; }\n"
    "%(s)s .rv-psix-chip em{ font-style:normal; font-family:var(--mono); font-size:11.5px;"
    " font-variant-numeric:tabular-nums; color:var(--ink-3); }\n"
    "%(s)s .rv-psix-chip em.rvp-up{ color:var(--up); }\n"
    "%(s)s .rv-psix-chip em.rvp-dn{ color:var(--down); }\n"
    "%(s)s .rv-psix-chip .st{ font-size:10.5px; padding:0 4px; border-radius:2px;"
    " background:#EFECE5; color:var(--ink-3); }\n"
    "%(s)s .rv-psix-empty{ font-size:12px; color:var(--ink-3); padding:2px 0; }\n"
    "%(s)s .rv-psix-hhi{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding-top:2px; }\n"
    "%(s)s .rv-psix-hhi svg{ flex:none; display:block; }\n"
    "%(s)s .rv-psix-hhi-meta{ font-size:11.5px; color:var(--ink-3); line-height:1.55; min-width:150px; flex:1; }\n"
    "%(s)s .rv-psix-hhi-meta b{ color:var(--ink); }\n"
    "%(s)s .rv-psix-tier{ display:flex; height:8px; border-radius:2px; overflow:hidden; gap:1px;"
    " margin-top:4px; background:#EFECE5; }\n"
    "%(s)s .rv-psix-rule{ font-size:11px; color:var(--ink-3); border-top:1px dotted var(--rule);"
    " padding-top:5px; line-height:1.55; }\n"
    "%(s)s .rv-psix-det{ margin-top:1px; }\n"
    "%(s)s .rv-psix-det > summary{ cursor:pointer; font-size:11.5px; color:var(--blue);"
    " list-style:none; user-select:none; }\n"
    "%(s)s .rv-psix-det > summary::-webkit-details-marker{ display:none; }\n"
    "%(s)s .rv-psix-det > summary::before{ content:'\\25B8 '; }\n"
    "%(s)s .rv-psix-det[open] > summary::before{ content:'\\25BE '; }\n"
    "%(s)s .rv-psix-det .table-wrapper{ margin:6px 0 0; border-color:var(--rule); }\n"
    "%(s)s .rv-psix-det table{ font-size:12px; min-width:0; }\n"
    "%(s)s .rv-psix-det thead th{ font-size:11px; padding:5px 7px; letter-spacing:.03em; }\n"
    "%(s)s .rv-psix-det tbody td{ padding:4px 7px; line-height:1.45; }\n"
    #   (5) 一、二节证据格（板块标签/依据/动作）紧凑卡
    "%(s)s .rvp-ev-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--tone, var(--blue)); border-radius:4px; padding:9px 13px;"
    " margin:6px 0 12px; max-width:var(--rv-col); display:flex; flex-direction:column; gap:5px; }\n"
    "%(s)s .rvp-ev-row{ display:grid; grid-template-columns:64px minmax(0,1fr); gap:8px;"
    " font-size:13px; line-height:1.62; align-items:baseline; }\n"
    "%(s)s .rvp-ev-lb{ font-size:11.5px; font-weight:600; color:var(--ink-3); white-space:nowrap; }\n"
    "%(s)s .rvp-ev-v{ color:var(--ink-2); min-width:0; }\n"
    "%(s)s .rvp-ev-row.is-tags .rvp-ev-v{ color:var(--ink); font-weight:600; }\n"
    "%(s)s .rvp-ev-row.is-act{ border-top:1px dotted var(--rule); padding-top:5px; margin-top:1px; }\n"
    "%(s)s .rvp-ev-row.is-act .rvp-ev-lb{ color:var(--accent); }\n"
    "%(s)s .rvp-ev-row.is-act .rvp-ev-v{ color:var(--ink); }\n"
    #   (6) 2 列键值表（如持仓摘要）→ 横向紧凑条
    "%(s)s .rvp-kv-strip{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr));"
    " gap:8px; margin:10px 0 14px; max-width:var(--rv-col); }\n"
    "%(s)s .rvp-kv-cell{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-radius:4px; padding:8px 11px; min-width:0; }\n"
    "%(s)s .rvp-kv-k{ font-size:11px; color:var(--ink-3); line-height:1.35; }\n"
    "%(s)s .rvp-kv-v{ font-size:13px; font-weight:600; color:var(--ink); margin-top:2px;"
    " line-height:1.5; font-variant-numeric:tabular-nums; }\n"
    #   (7) 三问下方复盘复核区（今日新挂 / 昨日核销 / 今天真正学到的）→ 正常字号分层卡片
    "%(s)s .rvp-ledger{ margin:14px 0 18px; max-width:var(--rv-col); display:flex;"
    " flex-direction:column; gap:14px; }\n"
    "%(s)s .rvp-ledger + .rvp-ledger{ margin-top:-4px; }\n"
    "%(s)s .rvp-lg-group{ display:flex; flex-direction:column; gap:8px; }\n"
    "%(s)s .rvp-lg-hd{ display:flex; align-items:center; gap:8px; font-size:13.5px;"
    " font-weight:700; color:var(--ink); padding-bottom:4px; border-bottom:1px solid var(--rule); }\n"
    "%(s)s .rvp-lg-hd small{ font-size:12px; font-weight:500; color:var(--ink-3); }\n"
    "%(s)s .rvp-hang-grid{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }\n"
    "%(s)s .rvp-hang-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--blue); border-radius:4px; padding:8px 11px;"
    " font-size:13px; line-height:1.6; color:var(--ink-2); }\n"
    "%(s)s .rvp-hang-id{ display:inline-block; font-family:var(--mono); font-size:11.5px;"
    " font-weight:700; color:var(--blue); background:#EEF2F7; padding:0 6px; border-radius:3px;"
    " margin-right:6px; }\n"
    "%(s)s .rvp-ver-list{ display:flex; flex-direction:column; gap:8px; }\n"
    "%(s)s .rvp-ver-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--ink-4); border-radius:4px; padding:10px 13px; }\n"
    "%(s)s .rvp-ver-card.is-hit{ border-left-color:var(--down); }\n"
    "%(s)s .rvp-ver-card.is-miss{ border-left-color:var(--up); }\n"
    "%(s)s .rvp-ver-card.is-void{ border-left-color:var(--ink-4); }\n"
    "%(s)s .rvp-ver-top{ display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;"
    " font-size:13.5px; font-weight:700; color:var(--ink); line-height:1.5; }\n"
    "%(s)s .rvp-ver-body{ font-size:13.5px; line-height:1.7; color:var(--ink-2); margin-top:4px; }\n"
    "%(s)s .rvp-learn-list{ display:flex; flex-direction:column; gap:8px; }\n"
    "%(s)s .rvp-learn-card{ display:grid; grid-template-columns:30px minmax(0,1fr); gap:10px;"
    " align-items:start; background:#FBF8F1; border:1px solid var(--rule);"
    " border-radius:4px; padding:10px 13px; }\n"
    "%(s)s .rvp-learn-no{ font-family:var(--mono); font-size:13px; font-weight:700;"
    " color:var(--gold); padding-top:2px; }\n"
    "%(s)s .rvp-learn-t{ font-size:14px; font-weight:700; color:var(--ink); line-height:1.55; }\n"
    "%(s)s .rvp-learn-b{ font-size:13.5px; line-height:1.7; color:var(--ink-2); margin-top:3px; }\n"
    #   (8) 0.2 资金主体三层 → 三层独立卡片 + 四档资金条
    "%(s)s .rvp-fund-wrap{ display:flex; flex-direction:column; gap:10px; margin:10px 0 14px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-fund-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--blue); border-radius:4px; padding:11px 14px; }\n"
    "%(s)s .rvp-fund-card.t-etf{ border-left-color:var(--blue); }\n"
    "%(s)s .rvp-fund-card.t-margin{ border-left-color:#B07A1E; }\n"
    "%(s)s .rvp-fund-card.t-flow{ border-left-color:var(--accent); }\n"
    "%(s)s .rvp-fund-hd{ display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;"
    " padding-bottom:6px; border-bottom:1px solid var(--rule); margin-bottom:7px; }\n"
    "%(s)s .rvp-fund-no{ font-family:var(--mono); font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .rvp-fund-hd b{ font-size:14px; font-weight:700; color:var(--ink); }\n"
    "%(s)s .rvp-fund-sum{ font-size:13px; color:var(--ink-2); margin-left:auto;"
    " font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-fund-sum b.rvp-up{ color:var(--up); }\n"
    "%(s)s .rvp-fund-sum b.rvp-dn{ color:var(--down); }\n"
    "%(s)s .rvp-fund-rows{ display:flex; flex-direction:column; gap:6px; }\n"
    "%(s)s .rvp-fund-row{ display:grid; grid-template-columns:92px minmax(0,1fr); gap:8px;"
    " font-size:13.5px; line-height:1.68; align-items:baseline; }\n"
    "%(s)s .rvp-fund-lb{ font-size:11.5px; font-weight:600; color:var(--ink-3); white-space:nowrap; }\n"
    "%(s)s .rvp-fund-v{ color:var(--ink-2); min-width:0; }\n"
    "%(s)s .rvp-fund-row.is-read{ border-top:1px dotted var(--rule); padding-top:6px; margin-top:2px; }\n"
    "%(s)s .rvp-fund-row.is-read .rvp-fund-lb{ color:var(--blue); }\n"
    "%(s)s .rvp-fund-row.is-read .rvp-fund-v{ color:var(--ink); }\n"
    "%(s)s .rvp-fund-plain{ font-size:13.5px; line-height:1.7; color:var(--ink-2); }\n"
    "%(s)s .rvp-tiers{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px;"
    " margin:6px 0 8px; padding:8px 10px; background:var(--paper); border:1px solid var(--rule);"
    " border-radius:4px; }\n"
    "%(s)s .rvp-tier-it{ min-width:0; }\n"
    "%(s)s .rvp-tier-top{ display:flex; justify-content:space-between; align-items:baseline;"
    " font-size:11.5px; margin-bottom:4px; }\n"
    "%(s)s .rvp-tier-top span{ color:var(--ink-3); }\n"
    "%(s)s .rvp-tier-top b{ font-family:var(--mono); font-size:12.5px; font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-tier-tr{ position:relative; height:7px; background:#EAE5DC; border-radius:2px; }\n"
    "%(s)s .rvp-tier-tr::before{ content:''; position:absolute; left:50%%; top:0; bottom:0;"
    " width:1px; background:var(--ink-4); }\n"
    "%(s)s .rvp-tier-bar{ position:absolute; top:0; bottom:0; border-radius:2px; }\n"
    "%(s)s .rvp-tier-bar.p{ left:50%%; background:var(--up); }\n"
    "%(s)s .rvp-tier-bar.n{ right:50%%; background:var(--down); }\n"
    #   (9) 三、消息面与驱动 → 驱动事件卡 + 盘后增量双列卡
    "%(s)s .rvp-news-list{ display:flex; flex-direction:column; gap:10px; margin:10px 0 16px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-news-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--blue); border-radius:4px; padding:11px 14px; }\n"
    "%(s)s .rvp-news-top{ display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;"
    " padding-bottom:6px; border-bottom:1px solid var(--rule); margin-bottom:7px; }\n"
    "%(s)s .rvp-news-no{ font-family:var(--mono); font-size:11.5px; font-weight:700;"
    " color:var(--blue); background:#EEF2F7; padding:0 6px; border-radius:3px; }\n"
    "%(s)s .rvp-news-title{ font-size:14px; font-weight:700; color:var(--ink); line-height:1.5; flex:1; min-width:200px; }\n"
    "%(s)s .rvp-news-tracks{ display:flex; flex-direction:column; gap:6px; }\n"
    "%(s)s .rvp-news-tr{ display:grid; grid-template-columns:64px minmax(0,1fr); gap:8px;"
    " font-size:13.5px; line-height:1.68; align-items:baseline; }\n"
    "%(s)s .rvp-news-lb{ font-size:11.5px; font-weight:600; color:var(--ink-3); white-space:nowrap; }\n"
    "%(s)s .rvp-news-v{ color:var(--ink-2); min-width:0; }\n"
    "%(s)s .rvp-news-tr.is-verify{ border-top:1px dotted var(--rule); padding-top:6px; margin-top:1px; }\n"
    "%(s)s .rvp-news-tr.is-verify .rvp-news-lb{ color:var(--accent); }\n"
    "%(s)s .rvp-news-tr.is-verify .rvp-news-v{ color:var(--ink); }\n"
    "%(s)s .rvp-post-grid{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px;"
    " margin:8px 0 14px; max-width:var(--rv-col); }\n"
    "%(s)s .rvp-post-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-radius:4px; padding:10px 12px; }\n"
    "%(s)s .rvp-post-k{ font-size:12px; font-weight:700; color:var(--blue); margin-bottom:4px; }\n"
    "%(s)s .rvp-post-v{ font-size:13px; line-height:1.65; color:var(--ink-2); }\n"
    #   (10) 五、明日盯盘重点 → 盯盘开关卡；七、收尾自查 → 分项自查卡
    "%(s)s .rvp-watch-list{ display:flex; flex-direction:column; gap:9px; margin:10px 0 14px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-watch-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--tone, var(--blue)); border-radius:4px; padding:10px 14px; }\n"
    "%(s)s .rvp-watch-card.is-star{ border-left-color:var(--accent); background:#FFFCFA; }\n"
    "%(s)s .rvp-watch-top{ display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;"
    " padding-bottom:5px; border-bottom:1px solid var(--rule); margin-bottom:6px; }\n"
    "%(s)s .rvp-watch-no{ font-family:var(--mono); font-size:11.5px; font-weight:700;"
    " color:var(--ink-3); }\n"
    "%(s)s .rvp-watch-card.is-star .rvp-watch-no{ color:var(--accent); }\n"
    "%(s)s .rvp-watch-title{ font-size:14px; font-weight:700; color:var(--ink); line-height:1.5; }\n"
    "%(s)s .rvp-watch-body{ font-size:13.5px; line-height:1.7; color:var(--ink-2); }\n"
    "%(s)s .rvp-check-list{ display:flex; flex-direction:column; gap:8px; margin:10px 0 14px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-check-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--rule-2); border-radius:4px; padding:9px 13px; }\n"
    "%(s)s .rvp-check-card.is-err{ border-left-color:var(--accent); background:#FFFCFA; }\n"
    "%(s)s .rvp-check-card.is-warn{ border-left-color:#B07A1E; }\n"
    "%(s)s .rvp-check-card.is-note{ border-left-color:var(--blue); }\n"
    "%(s)s .rvp-check-hd{ display:flex; align-items:baseline; gap:7px; flex-wrap:wrap;"
    " font-size:13.5px; font-weight:700; color:var(--ink); margin-bottom:4px; }\n"
    "%(s)s .rvp-check-no{ font-family:var(--mono); font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .rvp-check-body{ font-size:13px; line-height:1.68; color:var(--ink-2); }\n"
    "@media (max-width:760px){\n"
    "  %(s)s .rv-psix-grid, %(s)s .rvp-hang-grid, %(s)s .rvp-post-grid{ grid-template-columns:1fr; }\n"
    "  %(s)s .rvp-tiers{ grid-template-columns:repeat(2,minmax(0,1fr)); }\n"
    "  %(s)s .rv-ss-hd, %(s)s .rv-ss-row{ grid-template-columns:124px minmax(0,1fr) 70px 76px; }\n"
    "}\n"
) % {"s": _PAPER_SCOPE}


# ---------------------------------------------------------------- md2html 取用
_RENDER_MOD = None


def _render_module():
    """取兄弟模块 render（复用其 _md2html() 拿冻结副本，不重复实现加载逻辑）。

    为什么多级兜底：core 用 spec_from_file_location("_panel_v2_plugin_review_backend", ...)
    加载本插件，那种情况下本模块**没有父包**；测试里走 app.plugins.review.paper 包导入；
    backend 可能已经按路径加载过一份 render（名字 _panel_v2_review_render），优先复用，
    避免 md2html 被重复 exec 两次。
    """
    global _RENDER_MOD
    if _RENDER_MOD is not None:
        return _RENDER_MOD
    cached = sys.modules.get("_panel_v2_review_render")
    if cached is not None:
        _RENDER_MOD = cached
        return _RENDER_MOD
    if __package__:
        try:
            _RENDER_MOD = importlib.import_module(__package__ + ".render")
            return _RENDER_MOD
        except ImportError:
            pass
    try:
        _RENDER_MOD = importlib.import_module("app.plugins.review.render")
        return _RENDER_MOD
    except ImportError:
        pass
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "render.py")
    spec = importlib.util.spec_from_file_location("_panel_v2_review_render", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法为 render.py 建立 import spec: %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    _RENDER_MOD = module
    return module


def _md2html():
    """冻结副本 md2html（convert_md_to_html 等）；加载失败 → RuntimeError（由降级兜底）。"""
    return _render_module()._md2html()


# ---------------------------------------------------------------- 一、CSS 作用域化
def _strip_css_comments(text):
    """去 CSS 注释（保留字符串字面量内的 /*）。prelude 带注释会让作用域前缀插到注释与选择器之间，
    虽是合法 CSS 但难读且易误判，故先剥。"""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "/" and text[i:i + 2] == "/*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "\"'":
            q, j = c, i + 1
            while j < n and text[j] != q:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _iter_css_rules(css):
    """遍历顶层 CSS 规则 → [(prelude, body)]（字符串/注释安全跳过）。@media 体由调用方递归。"""
    blocks, i, n, seg = [], 0, len(css), 0
    while i < n:
        c = css[i]
        if c == "/" and css[i:i + 2] == "/*":
            j = css.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "\"'":
            q, i = c, i + 1
            while i < n and css[i] != q:
                i += 2 if css[i] == "\\" else 1
            i += 1
            continue
        if c == "{":
            prelude = css[seg:i]
            depth, j = 1, i + 1
            while j < n and depth:
                ch = css[j]
                if ch in "\"'":
                    q, j = ch, j + 1
                    while j < n and css[j] != q:
                        j += 2 if css[j] == "\\" else 1
                    j += 1
                    continue
                if ch == "/" and css[j:j + 2] == "/*":
                    k = css.find("*/", j + 2)
                    j = n if k < 0 else k + 2
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                j += 1
            blocks.append((prelude, css[i + 1:j - 1]))
            i = seg = j
            continue
        if c == "}":
            i = seg = i + 1
            continue
        i += 1
    return blocks


def _split_selectors(sel_text):
    """按顶层逗号切分选择器列表（括号内逗号如 :not(a,b) 不切）。"""
    parts, depth, buf = [], 0, []
    for ch in sel_text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def _scope_selectors(sel_text, scope):
    """选择器列表加作用域前缀。

    · :root / html / body → 作用域容器自身（变量与纸面底落在容器上，随子元素继承）
    · *                   → 作用域容器后代
    · 其它                → 逐条加 `scope ` 前缀
    逗号切分对括号（:not(...) / [attr]）免疫。
    """
    out = []
    for s in _split_selectors(sel_text):
        if s in (":root", "html", "body"):
            out.append(scope)
        elif s == "*":
            out.append(scope + " *")
        else:
            out.append(scope + " " + s)
    return ", ".join(out)


def _scope_css(css, scope):
    """把 report.css（唯一源）自动派生为作用域版 CSS（禁止手工复制第二份）。

    · 顶层规则逐条作用域化；@media(...) 递归作用域化后保留条件
    · @page / @media print 丢弃（面板内不导出 PDF）
    · 其它 at-rule（font-face/keyframes 等，本文件未使用）保守丢弃
    返回作用域后的 CSS 文本。
    """
    out = []
    for prelude, body in _iter_css_rules(css):
        p = _strip_css_comments(prelude).strip()
        if not p:
            continue
        if p.startswith("@page"):
            continue
        if p.startswith("@media"):
            if "print" in p.lower():
                continue
            out.append(p + "{" + _scope_css(body, scope) + "}")
            continue
        if p.startswith("@"):
            continue
        out.append(_scope_selectors(p, scope) + "{" + body + "}")
    return "\n".join(out)


def _css_escaped_scope(css, scope):
    """作用域自检（防御层）：顶层每条非 @ 规则的选择器都必须以 scope 开头。

    命中返回逃逸的选择器（供日志/降级），全部合规返回 None。
    @media 内的规则递归校验。用真实解析而非子串匹配（与编程规范 §4.8 同口径：
    子串判据会被注释/自身正确写法误伤）。
    """
    for prelude, body in _iter_css_rules(css):
        p = _strip_css_comments(prelude).strip()
        if not p:
            continue
        if p.startswith("@media"):
            bad = _css_escaped_scope(body, scope)
            if bad:
                return bad
            continue
        if p.startswith("@"):
            continue
        for sel in _split_selectors(p):
            if not sel.startswith(scope):
                return sel[:120]
    return None


_PAPER_CSS_CACHE = {"key": None, "css": None}


def _paper_scope_css():
    """派生（并缓存）纸面作用域 CSS。

    report.css 是唯一源（只读，固定路径 REPORT_CSS_PATH）；按 (mtime_ns, size, 垫片指纹) 缓存，
    变更即重算。垫片指纹一起进 key：2026-11-08 踩过——只改垫片、report.css 没动，缓存 key 不变
    就会一直吐旧 CSS（改了不生效，极易误判成“没改对”）。派生结果做机械自检：不得含未作用域的
    裸 :root{ / body{（否则返回 "" → 调用方抛错 → 降级回 v6）。
    返回 CSS 文本；md2html/report.css 缺失 → ""（调用方抛错降级）。
    """
    m = _md2html()
    if m is None:
        return ""
    css_path = REPORT_CSS_PATH
    try:
        st = os.stat(css_path)
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size,
           hashlib.md5(_PAPER_SHIELD.encode("utf-8")).hexdigest()[:12])
    if _PAPER_CSS_CACHE["key"] == key and _PAPER_CSS_CACHE["css"]:
        return _PAPER_CSS_CACHE["css"]
    try:
        with open(css_path, encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return ""
    scoped = _scope_css(raw, _PAPER_SCOPE)
    # 机械自检（防御层）：任一条规则逃逸作用域 → 拒绝使用，走降级
    if _css_escaped_scope(scoped, _PAPER_SCOPE):
        return ""
    scoped = scoped + _PAPER_SHIELD
    _PAPER_CSS_CACHE.update(key=key, css=scoped)
    return scoped


def reset_css_cache():
    """清派生 CSS 缓存（测试用；生产不需要）。"""
    _PAPER_CSS_CACHE.update(key=None, css=None)


# ---------------------------------------------------------------- 二、纸面管线
def _inline_svg_paper(html, md_dir, max_bytes=2_000_000):
    """纸面模式内联 charts/*.svg：**保留** <figure class="chart"> 结构，直接以 <svg> 替换 <img>。

    与 v6 路径（render._inline_svg 包 div.rv-chart + 改透明底）刻意不同：纸面是白底纸面，
    图表 SVG 自带暖白底（#FAF8F4）原样保留即可读（与独立 HTML 产物同口径）。
    读不到/超限/非 SVG → 原样保留（不编造、不阻断正文）。
    """
    if not html:
        return html
    count = {"n": 0}

    def _repl(m):
        src = m.group(1)
        if not md_dir or os.path.isabs(src):
            return m.group(0)
        base = os.path.realpath(md_dir)
        p = os.path.realpath(os.path.join(base, src))
        try:
            if os.path.commonpath([base, p]) != base:
                return m.group(0)
        except ValueError:
            return m.group(0)
        try:
            if not os.path.exists(p) or os.path.getsize(p) > max_bytes:
                return m.group(0)
            with open(p, encoding="utf-8") as f:
                svg = f.read()
        except OSError:
            return m.group(0)
        if "<svg" not in svg:
            return m.group(0)
        count["n"] += 1
        return svg

    return re.sub(r'<img[^>]*src="([^"]+\.svg)"[^>]*>', _repl, html)


def _paper_pipeline(md_text, md_dir):
    """完整管线渲染（md2html.convert_md_to_html）→ (title, masthead_html, body_html, footer)。

    抽 <header class="masthead">…</header> + <main class="doc">…</main> +
    <footer class="colophon">…</footer> 三段；正文内联 charts/*.svg（保留 figure.chart）
    后剥脚本。任一步不齐 → 抛错（调用方降级）。
    """
    m = _md2html()
    if m is None:
        raise RuntimeError("md2html 不可用")
    title, _date, full = m.convert_md_to_html(md_text, "")
    mh = re.search(r'<header class="masthead">[\s\S]*?</header>', full)
    doc = re.search(r'<main class="doc">([\s\S]*?)</main>', full)
    foot = re.search(r'<footer class="colophon">[\s\S]*?</footer>', full)
    if not mh or not doc:
        raise RuntimeError("纸面管线未产出 masthead/doc")
    body = _inline_svg_paper(doc.group(1).strip(), md_dir)
    body = re.sub(r'<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>', '', body, flags=re.I)
    body = re.sub(r'<\s*(?:script|iframe)\b[^>]*>', '', body, flags=re.I)
    body = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', '', body, flags=re.I)
    body = re.sub(r'(href|src)\s*=\s*(["\']?)\s*(?:javascript|vbscript):[^"\'\s>]*', r'\1=\2#', body, flags=re.I)
    return title, mh.group(0), body, (foot.group(0) if foot else "")


def _extract_table_block(html, start):
    """从 start 位置起，抓其后第一个 <div class="table-wrapper"><table>…</table></div>。

    返回 (thead_ths, tbody_rows, abs_start, caption_start, abs_end)；任一环节缺失 → None
    （调用方不变换）。thead_ths=[原始 th HTML…]；tbody_rows=[[原始 td HTML…]…]。
    只用于纸面展示层变换，不解析嵌套（复盘表无内嵌表/td，非贪婪匹配安全）。
    """
    tw = html.find('<div class="table-wrapper">', start)
    if tw < 0:
        return None
    end = html.find("</table></div>", tw)
    if end < 0:
        return None
    end += len("</table></div>")
    block = html[tw:end]
    # 匹配边界：<th/<tr/<td 后须紧跟空白或 >（裸 <th[\s\S] 会把 <thead> 的 th 前缀误吃，单测抓出的真 bug）
    ths = re.findall(r"<th(?=[\s>])[\s\S]*?</th>", block)
    if not ths:
        return None
    tb = re.search(r"<tbody>([\s\S]*?)</tbody>", block)
    if not tb:
        return None
    rows = []
    for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", tb.group(1)):
        tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
        if tds:
            rows.append(tds)
    if not rows:
        return None
    # 表前**紧邻**的标题段 <p><strong>…</strong></p>（md2html 标准结构）起点；合并时一并吸收，防与新组表头重复。
    # 只看前 160 字内且以 wrap 开头处结尾（全篇找会误捕更早无关段，把中间内容整段吞掉）；不满足则=tw。
    caption_start = tw
    pre = html[max(0, tw - 160):tw]
    mcap = re.search(r"<p[^>]*>\s*<strong>[\s\S]*?</strong></p>\s*\Z", pre)
    if mcap:
        caption_start = tw - (len(pre) - mcap.start())
    return ths, rows, tw, caption_start, end


def _merge_sector_front_back(html):
    """复盘 2.1「前排/退潮」两表（领涨 TOP10 / 领跌 BOTTOM10）→ 单表左右双栏（主人 2026-10-10）。

    两表结构完全对称（同 5 列、同表头、各 10 行）时，合并为一张表：
      · 顶行 = 组表头（前排 span5 / 退潮 span5），次行 = 原字段表头
      · 每行 = 左半（前排第 i 行）+ 右半（退潮第 i 行），中缝加 .tb-divide 分隔
    列数不等 / 任一表缺失 / 行数差过大 → 原样返回（不报错、不编造空行，宁可不合并）。
    仅展示层 HTML 变换（在 render_paper 里对已生成 body 后处理，旧端 _paper_review_renderer 同位置），
    不触碰 report.css 唯一源、不改 MD 内容源、不改数据口径。
    样式（.rv-tb-merge / .tb-divide / .tb-grp 等）见 _PAPER_SHIELD ④。
    """
    fi = html.find("领涨 TOP10")
    bi = html.find("领跌 BOTTOM10")
    if fi < 0 or bi < 0 or bi <= fi:
        return html
    front = _extract_table_block(html, fi)
    back = _extract_table_block(html, bi)
    if not front or not back:
        return html
    f_ths, f_rows, _f_start, f_cap, f_end = front
    b_ths, b_rows, _b_start, b_cap, b_end = back
    if len(f_ths) != len(b_ths) or len(f_ths) < 2:
        return html
    if any(len(r) != len(f_ths) for r in f_rows) or any(len(r) != len(b_ths) for r in b_rows):
        return html   # 行 td 数与表头不齐 → 非标准结构（可能正则误匹），不硬拼
    if abs(len(f_rows) - len(b_rows)) > 3:      # 行数差过大（一侧缺行）→ 不硬拼
        return html
    ncol = len(f_ths)

    def _divide(cell, first):
        """给中缝第一列加 tb-divide 类（保留原 class/style）。"""
        if not first:
            return cell
        if cell.startswith("<th") or cell.startswith("<td"):
            m = re.match(r"<(t[hd])([^>]*)>", cell)
            tag, attrs = m.group(1), m.group(2)
            if "tb-divide" in attrs:
                return cell
            if "class=" in attrs:
                attrs = re.sub(r"class=\"", 'class="tb-divide ', attrs, count=1)
            else:
                attrs = ' class="tb-divide"' + attrs
            return "<" + tag + attrs + ">" + cell[m.end():]
        return cell

    # 组表头行 + 字段行
    grp = ('<tr class="tb-grp">'
           '<th class="tb-front" colspan="' + str(ncol) + '">前排·领涨 TOP10（价格 pct）</th>'
           '<th class="tb-back tb-divide" colspan="' + str(ncol) + '">退潮·领跌 BOTTOM10</th></tr>')
    hdr_cells = "".join(
        [f_ths[k] for k in range(ncol)] +
        [_divide(b_ths[k], k == 0) for k in range(ncol)])
    hdr = '<tr>' + hdr_cells + '</tr>'
    nrow = max(len(f_rows), len(b_rows))
    body_rows = []
    for r in range(nrow):
        # 行宽已由上方防御保证=ncol；仅一侧缺行时补 — 占位（不编造数据）
        left = f_rows[r] if r < len(f_rows) else ["<td>—</td>"] * ncol
        right = b_rows[r] if r < len(b_rows) else ["<td>—</td>"] * ncol
        cells = "".join(left) + "".join(_divide(right[k], k == 0) for k in range(ncol))
        body_rows.append("<tr>" + cells + "</tr>")
    merged = (
        '<div class="table-wrapper"><table class="rv-tb-merge">\n'
        '<thead>\n' + grp + "\n" + hdr + "\n</thead>\n"
        '<tbody>\n' + "\n".join(body_rows) + "\n</tbody>\n"
        "</table></div>")
    # 替换：从「前表 caption」到「后表 wrapper 结束」整段替为合并表（两表连续的标准态，
    #  含两个旧 caption 一并吸收，组表头即新标题不残留）；若 caption 顺序异常（两表间夹了
    #  其它内容），从后往前分两段替，避免偏移失效。
    if f_cap <= f_end <= b_cap:
        html = html[:f_cap] + merged + html[b_end:]
    else:
        html = html[:b_cap] + "" + html[b_end:]
        html = html[:f_cap] + merged + html[f_end:]
    return html


# ---------------------------------------------------------------- 二·补、纸面降噪展示变换（2026-11-23）
# 纯展示层 HTML 后处理：只改 paper 渲染输出，不动 MD 原文、不动 report.css、不动 md2html。
# 所有变换均保守降级：结构识别不完整时原样返回，绝不丢原始数据、绝不编造数字。

def _plain_text(fragment):
    """剥掉 HTML 标签并反转义实体，供识别和解析数值。"""
    return _html_mod.unescape(re.sub(r"<[^>]+>", "", fragment or "")).strip()


def _parse_float(text):
    """提取字符串里的首个浮点值（兼容全角减号/正号/千分位/%/pp）；无则返回 None。"""
    s = (text or "").replace("\u2212", "-").replace("\uff0d", "-").replace("\u2013", "-")
    s = s.replace("\uff0b", "+").replace(",", "")
    m = re.search(r"([+-]?\d+(?:\.\d+)?)", s)
    return float(m.group(1)) if m else None


def _signed_cls(val):
    if val is None or abs(val) < 1e-12:
        return ""
    return "rvp-up" if val > 0 else "rvp-dn"


def _colorize_signed_span(text):
    """把文本里的带符号百分数/pp/亿/涨跌箭头短语轻量上红绿色（A股红涨绿跌；支持千分位）。"""
    esc_s = _html_mod.escape(text)
    esc_s = re.sub(
        r"(\d[\d,]*↑)",
        r'<span class="rvp-up">\1</span>',
        esc_s,
    )
    esc_s = re.sub(
        r"(\d[\d,]*↓)",
        r'<span class="rvp-dn">\1</span>',
        esc_s,
    )
    def _sgn(m):
        sign, body = m.group(1), m.group(2)
        cls = "rvp-up" if sign in ("+", "\uff0b") else "rvp-dn"
        return '<span class="%s">%s%s</span>' % (cls, sign, body)
    esc_s = re.sub(r"(?<![\d.,])([+＋]|[-−－–])(\d[\d,]*(?:\.\d+)?\s*(?:[%％]|pp|亿))", _sgn, esc_s)
    return esc_s


def _transform_key_metrics(html):
    """〇、关键数（3 行 ｜ 串烧）→ 5 格 KPI 仪表条。

    只处理含「AMV」且含「两市」或「总仓上限」且按 ｜ 切出 ≥4 段的 `<strong>关键数</strong>` 段；
    所有切出段落均完整落进对应卡（未归类段自动补卡），确保原始数字零丢失。
    """
    pat = re.compile(r"<p>\s*<strong>\s*关键数\s*</strong>\s*[：:]([\s\S]*?)</p>")

    def _repl(m):
        raw = _plain_text(m.group(1))
        segs = [s.strip() for s in re.split(r"[｜|]", raw) if s.strip()]
        if len(segs) < 4:
            return m.group(0)
        if not any("AMV" in s for s in segs) or not any(("两市" in s or "总仓上限" in s) for s in segs):
            return m.group(0)

        buckets = {"amv": [], "struct": [], "mood": [], "mkt": [], "gate": [], "other": []}
        for s in segs:
            if s.startswith("AMV") or s.startswith("MA10"):
                buckets["amv"].append(s)
            elif any(k in s for k in ("结构", "state", "多头", "板块")):
                buckets["struct"].append(s)
            elif any(k in s for k in ("涨停", "跌停", "连板", "首板", "回封", "炸板", "stage")):
                buckets["mood"].append(s)
            elif any(k in s for k in ("两市", "全A", "上涨", "中位数")):
                buckets["mkt"].append(s)
            elif any(k in s for k in ("总仓上限", "闸门", "实盘", "纸面实际")):
                buckets["gate"].append(s)
            else:
                buckets["other"].append(s)

        cards = []

        # 1) AMV（守卫：只有括号首段含 %/pp 时才上主值标签，避免旧格式 MA10 误占标签位）
        if buckets["amv"]:
            amv_s = " ｜ ".join(buckets["amv"])
            m_val = re.search(r"AMV\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", amv_s)
            if m_val:
                val_txt = m_val.group(1)
                chg_txt = m_val.group(2).strip()
                chg_first = chg_txt.split("，")[0].strip()
                rest_in_paren = "，".join(chg_txt.split("，")[1:]).strip()
                tail = amv_s[m_val.end():].strip(" ｜|，,")
                sub_parts = []
                if re.search(r"[%％]|pp", chg_first):
                    val_html = _html_mod.escape(val_txt) + ' <span class="rv-kpi-tag">' + _colorize_signed_span(chg_first) + "</span>"
                    if rest_in_paren:
                        sub_parts.append(rest_in_paren)
                else:
                    val_html = _html_mod.escape(val_txt)
                    sub_parts.append(chg_txt)
                if tail:
                    sub_parts.append(tail)
                sub_html = _colorize_signed_span(" · ".join(sub_parts))
            else:
                val_html = _colorize_signed_span(buckets["amv"][0])
                sub_html = _colorize_signed_span(" · ".join(buckets["amv"][1:]))
            cards.append(("AMV 活跃市值", val_html, sub_html))

        # 2) AMV 结构 · 广度（卡名与主值对齐，不造成「占比 = 空」误读）
        if buckets["struct"]:
            st_join = " · ".join(buckets["struct"])
            m_st = re.search(r"(?:结构|state)\s*[=＝]?\s*(多|空)\s*[（(]([^）)]+)[）)]", st_join)
            if m_st:
                st_word = m_st.group(1)
                st_cls = "rvp-up" if st_word == "多" else "rvp-dn"
                val_html = '<span class="%s">%s</span> <span class="rv-kpi-tag" style="color:var(--ink-3)">%s</span>' % (
                    st_cls, _html_mod.escape(st_word), _html_mod.escape(m_st.group(2).strip()))
                others = [x for x in buckets["struct"] if not re.match(r"^(?:结构|state)\b", x)]
                sub_html = _colorize_signed_span(" · ".join(others))
            else:
                val_html = _colorize_signed_span(buckets["struct"][0])
                sub_html = _colorize_signed_span(" · ".join(buckets["struct"][1:]))
            cards.append(("AMV 结构 · 广度", val_html, sub_html))

        # 3) 涨停 · 情绪（双口径并列展示 + 副行去复读、口径零丢失）
        if buckets["mood"]:
            md_s = " ／ ".join(buckets["mood"])
            m_dual = re.search(
                r"涨停\s*(\d+)\s*[（(]([^）)]+)[）)]\s*[／/]\s*(\d+)\s*[（(]([^）)]+)[）)]",
                md_s,
            )
            m_zt = re.search(r"涨停\s*(\d+)", md_s)
            m_dt = re.search(r"跌停\s*(\d+)", md_s)
            if m_dual:
                val_html = (
                    '涨停 <span class="rvp-up">%s</span>'
                    '<span class="rv-kpi-tag" style="color:var(--ink-3)">/ 池 <span class="rvp-up">%s</span></span>'
                    % (m_dual.group(1), m_dual.group(3))
                )
                if m_dt:
                    val_html += ' <span class="rv-kpi-tag" style="color:var(--ink-3)">· 跌停 <span class="rvp-dn">%s</span></span>' % m_dt.group(1)
                rest_after = md_s[m_dual.end():].strip(" ／/·")
                rest_after = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", rest_after).strip(" ／/·")
                sub_parts = ["%s / %s" % (m_dual.group(2).strip(), m_dual.group(4).strip())]
                if rest_after:
                    sub_parts.append(rest_after)
                sub_html = _colorize_signed_span(" · ".join(sub_parts))
            elif m_zt:
                val_html = '涨停 <span class="rvp-up">%s</span>' % m_zt.group(1)
                if m_dt:
                    val_html += ' <span class="rv-kpi-tag" style="color:var(--ink-3)">· 跌停 <span class="rvp-dn">%s</span></span>' % m_dt.group(1)
                rest_after = re.sub(r"^涨停\s*\d+\s*[／/·]*", "", md_s)
                rest_after = re.sub(r"^跌停\s*\d+\s*[／/·]*", "", rest_after).strip(" ／/·")
                sub_html = _colorize_signed_span(rest_after) if rest_after else ""
            else:
                val_html = _colorize_signed_span(buckets["mood"][0])
                sub_html = _colorize_signed_span(" · ".join(buckets["mood"][1:]))
            cards.append(("涨停 · 情绪", val_html, sub_html))

        # 4) 两市成交 · 涨跌
        if buckets["mkt"]:
            mkt_s = " · ".join(buckets["mkt"])
            m_amt = re.search(r"两市\s*([\d,]+(?:\.\d+)?\s*亿)\s*[（(]([^）)]+)[）)]", mkt_s)
            if m_amt:
                inner = m_amt.group(2)
                m_pct = re.search(r"([+＋\-−－–]\d+(?:\.\d+)?[%％])", inner)
                tag = _colorize_signed_span(m_pct.group(1)) if m_pct else _colorize_signed_span(inner.split("／")[0])
                val_html = _html_mod.escape(m_amt.group(1)) + ' <span class="rv-kpi-tag">' + tag + "</span>"
                rest = [x for x in buckets["mkt"] if not x.startswith("两市")]
                sub_parts = [inner] + rest
                sub_html = _colorize_signed_span(" · ".join(sub_parts))
            else:
                val_html = _colorize_signed_span(buckets["mkt"][0])
                sub_html = _colorize_signed_span(" · ".join(buckets["mkt"][1:]))
            cards.append(("两市成交 · 涨跌", val_html, sub_html))

        # 5) 仓位闸门 · 实盘
        if buckets["gate"]:
            g_s = " · ".join(buckets["gate"])
            m_cap = re.search(r"总仓上限\s*(\d+(?:\.\d+)?%)\s*[（(]([^）)]+)[）)]", g_s)
            if m_cap:
                val_html = _html_mod.escape(m_cap.group(1)) + ' <span class="rv-kpi-tag" style="color:var(--ink-3)">' + _html_mod.escape(m_cap.group(2).strip()) + "</span>"
                tail = g_s[m_cap.end():].strip(" ，,·")
                sub_html = _colorize_signed_span(tail) if tail else "—"
            else:
                val_html = _colorize_signed_span(g_s)
                sub_html = ""
            cards.append(("仓位闸门 · 实盘", val_html, sub_html))

        # 兜底：其它未归类段（超长时按 ／ 拆首项上主值，其余入副行防版式爆行）
        if buckets["other"]:
            first_o = buckets["other"][0]
            rest_o = list(buckets["other"][1:])
            if len(first_o) > 28 and ("／" in first_o or "/" in first_o):
                parts_o = [x.strip() for x in re.split(r"[／/]", first_o) if x.strip()]
                head_o = parts_o[0]
                rest_o = parts_o[1:] + rest_o
            else:
                head_o = first_o
            cards.append(("指数 · 补充", _colorize_signed_span(head_o),
                          _colorize_signed_span(" · ".join(rest_o))))

        if len(cards) < 3:
            return m.group(0)
        items_html = "".join(
            '<div class="rv-kpi-item"><div class="rv-kpi-k">%s</div>'
            '<div class="rv-kpi-v">%s</div>%s</div>'
            % (_html_mod.escape(k), v, ('<div class="rv-kpi-s">%s</div>' % sub if sub else ""))
            for k, v, sub in cards
        )
        return '<div class="rv-kpi-bar" aria-label="关键数总览">%s</div>' % items_html

    return pat.sub(_repl, html, count=1)


def _transform_index_seesaw(html):
    """指数涨跌对照表（如 0.3 跷跷板翻身）→ 零轴双向涨跌条 + 折叠原表。

    识别口径：首列表头为「指数」，含「涨跌」列且至少含一个「收盘」列，3~12 行，每行涨跌均为数值；
    排除含 ≥3 个分时列（HH:MM）的矩阵表。
    可见行自动展示「昨收 → 今收」（若有昨收列），排序按全天涨跌升序，原表收进折叠区零丢失。
    """
    pat = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')
    time_hdr_re = re.compile(r"^\d{1,2}:\d{2}")

    def _repl(m):
        block = m.group(0)
        hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block)
        bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
        if not hm or not bm:
            return block
        ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
        if len(ths) < 4 or ths[0] != "指数":
            return block
        if sum(1 for h in ths if time_hdr_re.match(h)) >= 3:
            return block
        pct_i = next((i for i, h in enumerate(ths) if "涨跌" in h), None)
        close_is = [i for i, h in enumerate(ths) if "收盘" in h or "昨收" in h]
        amp_i = next((i for i, h in enumerate(ths) if "振幅" in h), None)
        low_i = next((i for i, h in enumerate(ths) if "最低" in h), None)
        if pct_i is None or not close_is:
            return block
        close_i = close_is[-1]                          # 当日收盘（最右侧收盘列）
        prev_i = close_is[0] if len(close_is) >= 2 else None  # 上日收盘（左侧收盘/昨收列）

        rows = []
        for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", bm.group(1)):
            tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
            if len(tds) != len(ths):
                return block
            name = _plain_text(tds[0])
            pct_val = _parse_float(_plain_text(tds[pct_i]))
            if not name or pct_val is None:
                return block
            close_txt = _plain_text(tds[close_i])
            prev_txt = _plain_text(tds[prev_i]) if prev_i is not None else ""
            amp_txt = _plain_text(tds[amp_i]) if amp_i is not None else "—"
            amp_val = _parse_float(amp_txt) if amp_i is not None else None
            # 表格里被特意加粗的最低价（如上证破 3500 的 **3,476.65**）升格为行内标签
            low_flag = ""
            if low_i is not None and "<strong>" in tds[low_i]:
                lt = _plain_text(tds[low_i])
                if lt and lt != "—":
                    low_flag = "低 " + lt
            rows.append({
                "name": name, "prev": prev_txt, "close": close_txt, "pct": pct_val,
                "pct_txt": _plain_text(tds[pct_i]),
                "amp_txt": amp_txt or "—", "amp": amp_val,
                "low_flag": low_flag,
            })

        if not (3 <= len(rows) <= 12):
            return block

        rows.sort(key=lambda r: r["pct"])
        max_pct = max([abs(r["pct"]) for r in rows] + [0.5])
        max_amp = max([r["amp"] for r in rows if r["amp"] is not None] + [1.0])
        has_prev = any(r["prev"] and r["prev"] != "—" for r in rows)

        row_html = []
        for r in rows:
            bar_w = max(2.0, min(49.0, abs(r["pct"]) / max_pct * 48.0))
            bar_cls = "p" if r["pct"] > 0 else "n"
            pct_cls = "u" if r["pct"] > 0 else ("d" if r["pct"] < 0 else "z")
            flag_html = ('<span class="rv-ss-flag">%s</span>' % _html_mod.escape(r["low_flag"])) if r["low_flag"] else ""
            if has_prev and r["prev"] and r["prev"] != "—":
                price_html = '%s<i>→</i>%s' % (_html_mod.escape(r["prev"]), _html_mod.escape(r["close"]))
            else:
                price_html = _html_mod.escape(r["close"])
            if r["amp"] is not None:
                amp_px = max(8, int(round(r["amp"] / max_amp * 54)))
                amp_html = '<i style="width:%dpx"></i>%s' % (amp_px, _html_mod.escape(r["amp_txt"]))
            else:
                amp_html = _html_mod.escape(r["amp_txt"])
            row_html.append(
                '<div class="rv-ss-row">'
                '<div class="rv-ss-nm"><b>%s%s</b><small>%s</small></div>'
                '<div class="rv-ss-track"><div class="rv-ss-bar %s" style="width:%.1f%%"></div></div>'
                '<div class="rv-ss-pct %s">%s</div>'
                '<div class="rv-ss-amp">%s</div>'
                '</div>' % (
                    _html_mod.escape(r["name"]), flag_html, price_html,
                    bar_cls, bar_w, pct_cls, _html_mod.escape(r["pct_txt"]), amp_html,
                )
            )

        left_hd = "指数 · 昨收 → 今收" if has_prev else "指数 · 收盘"
        return (
            '<div class="rv-seesaw" aria-label="指数涨跌对比">'
            '<div class="rv-ss-hd"><span>%s</span><span>全天涨跌（零轴居中）</span>'
            '<span>涨跌幅</span><span>日内振幅</span></div>'
            % left_hd
            + "".join(row_html)
            + '<details class="rv-fold-tbl"><summary>展开原始开 / 低 / 收点位表（%d 指数）</summary>%s</details>'
            '</div>' % (len(rows), block)
        )

    return pat.sub(_repl, html)


# 六格名称映射（兼容「冷门背离」与历史「冷门流入」）
_SIX_META = {
    "持续吸金": ("01", "c-up", "d5"),
    "冷门背离": ("02", "c-blue", "d5"),
    "冷门流入": ("02", "c-blue", "d5"),
    "强共振":   ("03", "c-up", "limitup"),
    "共振流出": ("04", "c-dn", "d1"),
    "杠杆背离": ("05", "c-warn", "div"),
    "涨停集中": ("06", "c-warn", "hhi"),
}


def _norm_six_col(h):
    """去掉表头里可能带有的单位括号（如 pct(%) / d1(pp)）并小写化。"""
    s = re.sub(r"\s*[（(][^）)]*[）)]\s*$", "", (h or "").strip())
    return s.strip().lower()


def _colorize_six_table_cells(table_html):
    """给六格明细表的 pct / d1 / d5 列补上红绿着色（剔除统计量「残差」；兼容带单位后缀表头）。"""
    hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", table_html)
    bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", table_html)
    if not hm or not bm:
        return table_html
    ths = [_norm_six_col(_plain_text(x)) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
    signed_cols = {i for i, h in enumerate(ths) if h in ("pct", "d1", "d5")}
    if not signed_cols:
        return table_html

    def _row_sub(rm):
        tr = rm.group(0)
        idx = [0]

        def _td_sub(tm):
            i = idx[0]
            idx[0] += 1
            cell = tm.group(0)
            if i not in signed_cols or "pct--" in cell:
                return cell
            v = _parse_float(_plain_text(cell))
            cls = _signed_cls(v)
            if not cls:
                return cell
            m_open = re.match(r"<td([^>]*)>", cell)
            attrs = m_open.group(1)
            if 'class="' in attrs:
                attrs = re.sub(r'class="', 'class="%s ' % cls, attrs, count=1)
            else:
                attrs = ' class="%s"' % cls + attrs
            return "<td" + attrs + ">" + cell[m_open.end():]

        return re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, tr)

    new_body = re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1))
    return table_html[:bm.start(1)] + new_body + table_html[bm.end(1):]


def _parse_html_table(wrapper_html):
    """<div class="table-wrapper">...</div> → (headers, rows_plain, rows_raw_tds) 或 None。"""
    hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", wrapper_html)
    bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", wrapper_html)
    if not hm or not bm:
        return None
    ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
    if not ths:
        return None
    rows_plain, rows_raw = [], []
    for tr in re.findall(r"<tr(?=[\s>])([\s\S]*?)</tr>", bm.group(1)):
        tds = re.findall(r"<td(?=[\s>])[\s\S]*?</td>", tr)
        if len(tds) != len(ths):
            continue
        rows_plain.append([_plain_text(x) for x in tds])
        rows_raw.append(tds)
    return ths, rows_plain, rows_raw


def _build_sub_table(ths, rows_raw):
    """把拆出来的若干原始 td 行重建成 table-wrapper 并给 pct/d1/d5 着色。"""
    head = "".join("<th>%s</th>" % _html_mod.escape(h) for h in ths)
    body = "\n".join("<tr>" + "".join(tds) + "</tr>" for tds in rows_raw)
    tbl = ('<div class="table-wrapper"><table><thead><tr>%s</tr></thead>'
           '<tbody>%s</tbody></table></div>' % (head, body))
    return _colorize_six_table_cells(tbl)


def _build_six_chips(cell_name, ths, rows_plain):
    """从单格明细行生成卡片顶部的芯片列表 HTML。"""
    if not rows_plain:
        return ""
    idx_map = {_norm_six_col(h): i for i, h in enumerate(ths)}
    bi = idx_map.get("板块", 0)
    pi = idx_map.get("pct")
    d1i = idx_map.get("d1")
    d5i = idx_map.get("d5")
    si = idx_map.get("state") if "state" in idx_map else idx_map.get("结构")
    zti = idx_map.get("涨停") if "涨停" in idx_map else idx_map.get("涨停家数")
    mode = _SIX_META.get(cell_name, ("", "", "d5"))[2]

    chips = []
    for r in rows_plain[:6]:
        nm = r[bi] if bi < len(r) else ""
        if not nm or nm in ("今日无", "无", "—"):
            continue
        pct_s = r[pi] if (pi is not None and pi < len(r)) else ""
        d1_s = r[d1i] if (d1i is not None and d1i < len(r)) else ""
        d5_s = r[d5i] if (d5i is not None and d5i < len(r)) else ""
        st_s = r[si] if (si is not None and si < len(r)) else ""
        zt_s = r[zti] if (zti is not None and zti < len(r)) else ""

        def _em(txt, prefix="", suf=""):
            if not txt or txt == "—":
                return ""
            v = _parse_float(txt)
            cls = _signed_cls(v)
            c_attr = (' class="%s"' % cls) if cls else ""
            return "<em%s>%s%s%s</em>" % (c_attr, _html_mod.escape(prefix), _html_mod.escape(txt), _html_mod.escape(suf))

        parts = [_html_mod.escape(nm)]
        if mode == "d5":
            parts.append(_em(d5_s, "d5 "))
        elif mode == "limitup":
            if pct_s and pct_s != "—":
                parts.append(_em(pct_s, "", "%" if "%" not in pct_s else ""))
            if zt_s and zt_s != "—":
                parts.append("<em>%s 家</em>" % _html_mod.escape(zt_s))
            if st_s and st_s != "多":
                parts.append('<span class="st">未转多</span>')
        elif mode == "d1":
            parts.append(_em(d1_s, "d1 "))
        elif mode == "div":
            if pct_s and pct_s != "—":
                parts.append(_em(pct_s, "", "%" if "%" not in pct_s else ""))
            if d1_s and d1_s != "—":
                parts.append(_em(d1_s, "d1 "))
        elif mode == "hhi":
            if zt_s and zt_s != "—":
                parts.append("<em>%s 家</em>" % _html_mod.escape(zt_s))
        else:
            parts.append(_em(d1_s or d5_s))
        chips.append('<span class="rv-psix-chip">%s</span>' % " ".join(p for p in parts if p))
    return "".join(chips)


def _build_hhi_svg(hhi_text, avg_val):
    """把「HHI 近 5 日：11-17 0.0571（36 家）｜...」转成轻量内联 SVG 柱图。"""
    pts = re.findall(r"(\d{1,2}-\d{1,2})\s+(\d+\.\d+)(?:\s*[（(]([^）)]+)[）)])?", hhi_text or "")
    if len(pts) < 3:
        return ""
    vals = [float(v) for _, v, _ in pts]
    vmax = max(vals + ([avg_val] if avg_val is not None else []) + [0.02]) * 1.15
    n = len(pts)
    W, H = 216, 46
    top, bot = 4, 34
    bar_span = W / float(n)
    bar_w = max(14.0, min(26.0, bar_span * 0.62))
    els = [
        '<svg viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="HHI 近5日走势">'
        '<title>HHI 近 %d 日走势</title><desc>各日涨停集中度 HHI 柱图及均值虚线</desc>'
        % (W, H, W, H, n)
    ]
    if avg_val is not None and vmax > 0:
        ay = bot - (avg_val / vmax) * (bot - top)
        els.append('<line x1="0" y1="%.1f" x2="%d" y2="%.1f" stroke="#8A6A00" stroke-width="1" '
                   'stroke-dasharray="3 2" opacity="0.75"/>' % (ay, W, ay))
    for i, (dt, v_s, cnt_s) in enumerate(pts):
        v = float(v_s)
        bh = max(3.0, (v / vmax) * (bot - top))
        x = i * bar_span + (bar_span - bar_w) / 2.0
        y = bot - bh
        is_last = (i == n - 1)
        is_above = (avg_val is not None and v > avg_val)
        fill = "#1B3A5C" if is_last else ("#B07A1E" if is_above else "#C9C2B6")
        op = ' opacity="0.72"' if (not is_last and is_above) else ""
        els.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="1" fill="%s"%s>'
                   '<title>%s: %s%s</title></rect>'
                   % (x, y, bar_w, bh, fill, op, _html_mod.escape(dt), _html_mod.escape(v_s),
                      (" (" + _html_mod.escape(cnt_s) + ")") if cnt_s else ""))
        fw = ' font-weight="600" fill="#1B3A5C"' if is_last else ' fill="#6E767F"'
        els.append('<text x="%.1f" y="44" text-anchor="middle" font-size="9"%s>%s</text>'
                   % (x + bar_w / 2.0, fw, _html_mod.escape(dt)))
    els.append("</svg>")
    return "".join(els)


def _build_limitup_visual(zt_text, hhi_text, hit_text, fallback_chips=""):
    """给第 6 格（涨停集中）生成芯片 + HHI 柱图 + 梯队条（含 hithink 总家数与首板占比）。"""
    chips_html = ""
    if zt_text:
        m_top3 = re.search(r"前三\s*([^；;。]+?)(?:[（(]([^）)]+)[）)])?[；;。]", zt_text)
        m_pool = re.search(r"涨停\s*(\d+\s*家(?:\s*[（(][^）)]+[）)])?)", zt_text)
        if m_top3:
            segs = [s.strip() for s in re.split(r"[/／、]", m_top3.group(1)) if s.strip()]
            c_list = []
            for s in segs:
                mm = re.match(r"^([^\d\s]+)\s*(\d+)$", s)
                if mm:
                    c_list.append('<span class="rv-psix-chip">%s <em>%s 家</em></span>'
                                  % (_html_mod.escape(mm.group(1)), mm.group(2)))
                else:
                    c_list.append('<span class="rv-psix-chip">%s</span>' % _html_mod.escape(s))
            sum_bits = []
            if m_top3.group(2):
                sum_bits.append(m_top3.group(2).strip())
            if m_pool:
                sum_bits.append("总 " + m_pool.group(1).strip())
            if sum_bits:
                c_list.append('<span class="rv-psix-chip" style="color:var(--ink-3)">%s</span>'
                              % _html_mod.escape(" · ".join(sum_bits)))
            chips_html = '<div class="rv-psix-chips">%s</div>' % "".join(c_list)
    if not chips_html and fallback_chips:
        chips_html = '<div class="rv-psix-chips">%s</div>' % fallback_chips

    m_avg = re.search(r"5\s*日均\s*(\d+\.\d+)", (zt_text or "") + " " + (hit_text or ""))
    avg_val = float(m_avg.group(1)) if m_avg else None
    svg_html = _build_hhi_svg(hhi_text, avg_val)

    # 梯队比例条（保留首板占比括号如 88.6%）
    tier_html = ""
    tier_txt = ""
    if zt_text:
        tiers = re.findall(r"(首板|\d+\s*板)\s*(\d+)\s*家(?:\s*[（(]([^）)]+)[）)])?", zt_text)
        if tiers:
            tot = sum(int(n) for _, n, _ in tiers) or 1
            colors = ("#C9C2B6", "#B07A1E", "#C0392B", "#14181D", "#1B3A5C")
            bars = "".join(
                '<span style="width:%.2f%%;background:%s" title="%s %s 家%s"></span>'
                % (max(1.2, int(n) / float(tot) * 100.0), colors[min(i, len(colors) - 1)],
                   _html_mod.escape(lb), n, ("（" + _html_mod.escape(pct) + "）") if pct else "")
                for i, (lb, n, pct) in enumerate(tiers)
            )
            tier_txt = " · ".join(
                "%s %s%s" % (lb.replace(" ", ""), n, ("（%s）" % pct.strip()) if pct else "")
                for lb, n, pct in tiers
            )
            tier_html = '<div class="rv-psix-tier">%s</div>' % bars

    meta_lines = []
    if avg_val is not None:
        cmp_note = ""
        if zt_text:
            m_cmp = re.search(r"(低于均值[^。]*|高于均值[^。]*)", zt_text)
            if m_cmp:
                cmp_note = " · " + m_cmp.group(1).strip()
        dashed_hint = "（虚线）" if svg_html else ""
        meta_lines.append('<div>5 日均 <b style="color:var(--gold)">%.4f</b>%s%s</div>'
                          % (avg_val, dashed_hint, _html_mod.escape(cmp_note)))
    if tier_txt:
        meta_lines.append("<div>%s</div>" % _html_mod.escape(tier_txt))
    if tier_html:
        meta_lines.append(tier_html)

    hhi_block = ""
    if svg_html or meta_lines:
        hhi_block = '<div class="rv-psix-hhi">%s<div class="rv-psix-hhi-meta">%s</div></div>' % (
            svg_html, "".join(meta_lines))
    return chips_html + hhi_block


def _transform_appendix_six(html):
    """附录 A、六格判据与明细 → 2×3 纸面六格卡片 + 折叠明细。

    兼容三种复盘格式：
      A) 11-23 分格多表 + 涨停集中/HHI近5日段落 → 每格带芯片 + 折叠明细，第 6 格带 HHI 柱图与梯队条；
      B) 11-18/19 摘要表 + 单张按「格」列合并的明细表 → 自动按格拆分进对应卡片；
      C) 11-20 摘要表 + rvchart 散点图 → 摘要表转 6 张卡片，散点图与文字说明原样保留在下方。
    非标准结构原样返回，绝不丢内容。
    """
    sec_re = re.compile(r'<section class="sec[^"]*">[\s\S]*?</section>')

    def _sec_repl(sm):
        sec = sm.group(0)
        mh = re.search(r'<h2 class="sec-h">[\s\S]*?</h2>', sec)
        if not mh:
            return sec
        h_txt = _plain_text(mh.group(0))
        if "六格" not in h_txt:
            return sec

        body_start = mh.end()
        body_end = sec.rfind("</section>")
        if body_end <= body_start:
            return sec
        body = sec[body_start:body_end]

        # 找第一张表（六格判据摘要表）
        m_sum = re.search(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>', body)
        if not m_sum:
            return sec
        parsed_sum = _parse_html_table(m_sum.group(0))
        if not parsed_sum:
            return sec
        sum_ths, sum_rows, _ = parsed_sum
        if len(sum_ths) < 3 or sum_ths[0] != "格" or not (4 <= len(sum_rows) <= 6):
            return sec
        if not any("判据" in h for h in sum_ths) or not any("命中" in h for h in sum_ths):
            return sec

        crit_i = next(i for i, h in enumerate(sum_ths) if "判据" in h)
        hit_i = next(i for i, h in enumerate(sum_ths) if "命中" in h)
        sort_i = next((i for i, h in enumerate(sum_ths) if "排序" in h), None)

        cells = []
        cell_by_name = {}
        for idx, r in enumerate(sum_rows):
            nm = r[0]
            no, tone_cls, _ = _SIX_META.get(nm, ("0%d" % (idx + 1), "c-blue", "d5"))
            item = {
                "no": no, "tone": tone_cls, "name": nm,
                "criteria": r[crit_i], "hit": r[hit_i],
                "sort": r[sort_i] if (sort_i is not None and sort_i < len(r)) else "",
                "cap": "", "tbl_html": "", "ths": [], "rows_plain": [],
            }
            cells.append(item)
            cell_by_name[nm] = item

        rest = body[m_sum.end():]
        consumed_spans = []

        # ---- 模式 A：各格独立标题 + 明细表（如 <p><strong>持续吸金（6）</strong></p> + table-wrapper）
        sub_pat = re.compile(
            r"<p>\s*<strong>([^<]+)</strong>\s*</p>\s*(<div class=\"table-wrapper\"><table>[\s\S]*?</table></div>)"
        )
        for mm in sub_pat.finditer(rest):
            cap = _plain_text(mm.group(1))
            matched_name = next((nm for nm in cell_by_name if cap.startswith(nm)), None)
            if not matched_name:
                continue
            parsed = _parse_html_table(mm.group(2))
            if not parsed:
                continue
            c = cell_by_name[matched_name]
            c["cap"] = cap
            c["ths"], c["rows_plain"], _ = parsed
            c["tbl_html"] = _colorize_six_table_cells(mm.group(2))
            consumed_spans.append((mm.start(), mm.end()))

        # ---- 模式 B：单张带「格」列的合并明细表（11-18/19 格式）
        if not consumed_spans:
            m_all = re.search(
                r"(?:<p>\s*<strong>[^<]*明细[^<]*</strong>\s*</p>\s*)?"
                r'(<div class="table-wrapper"><table>[\s\S]*?</table></div>)',
                rest,
            )
            if m_all:
                parsed = _parse_html_table(m_all.group(1))
                if parsed and parsed[0] and parsed[0][0] == "格" and len(parsed[0]) >= 3:
                    all_ths, all_plain, all_raw = parsed
                    sub_ths = all_ths[1:]
                    cur_g = None
                    grouped = {nm: ([], []) for nm in cell_by_name}
                    for rp, rr in zip(all_plain, all_raw):
                        g = rp[0].strip() or cur_g
                        if g:
                            cur_g = g
                        if cur_g in grouped:
                            if rp[1].strip() in ("今日无", "无", "—"):
                                continue
                            grouped[cur_g][0].append(rp[1:])
                            grouped[cur_g][1].append(rr[1:])
                    if any(v[0] for v in grouped.values()):
                        for nm, (rpl, rrw) in grouped.items():
                            if not rpl:
                                continue
                            c = cell_by_name[nm]
                            c["ths"] = sub_ths
                            c["rows_plain"] = rpl
                            c["tbl_html"] = _build_sub_table(sub_ths, rrw)
                        consumed_spans.append((m_all.start(), m_all.end()))

        # ---- 吸收「涨停集中：...」与「HHI 近 5 日：...」段落进第 6 格
        zt_text, hhi_text = "", ""
        zt_cell = cell_by_name.get("涨停集中")
        if zt_cell is not None:
            for m_p in re.finditer(r"<p>[\s\S]*?</p>", rest):
                if any(a <= m_p.start() and m_p.end() <= b for a, b in consumed_spans):
                    continue
                pt = _plain_text(m_p.group(0))
                if pt.startswith("涨停集中：") or pt.startswith("涨停集中:"):
                    zt_text = pt
                    consumed_spans.append((m_p.start(), m_p.end()))
                elif pt.startswith("HHI 近 5 日") or pt.startswith("HHI近5日"):
                    hhi_text = pt
                    consumed_spans.append((m_p.start(), m_p.end()))

        # 去掉已消费片段，保留未消费的散点图 / 口径说明 / 梯队段落
        consumed_spans.sort()
        tail_parts, cur = [], 0
        for a, b in consumed_spans:
            if a > cur:
                tail_parts.append(rest[cur:a])
            cur = max(cur, b)
        tail_parts.append(rest[cur:])
        leftover = "".join(tail_parts).strip()

        # 组装 2×3 纸面六格卡
        card_htmls = []
        for c in cells:
            nm = c["name"]
            # 右上计数标签：摘要列原文优先（保住「6（昨 4）」环比）；仅在摘要为纯数字时采纳标题「前 5，共 24」补充
            raw_hit = c["hit"].strip()
            if nm == "涨停集中":
                m_h = re.match(r"(\d+\.\d+)", raw_hit)
                hit_disp = ("HHI " + m_h.group(1)) if m_h else raw_hit
            elif re.fullmatch(r"\d+", raw_hit):
                cap_extra = ""
                if c["cap"]:
                    m_cnt = re.search(r"[（(]([^）)]+)[）)]", c["cap"])
                    if m_cnt and not m_cnt.group(1).strip().isdigit():
                        cap_extra = m_cnt.group(1).strip()
                if cap_extra:
                    hit_disp = cap_extra
                else:
                    hit_disp = "0 命中" if raw_hit == "0" else ("命中 " + raw_hit)
            else:
                hit_disp = ("命中 " + raw_hit) if re.match(r"^\d+\s*[（(]", raw_hit) else raw_hit

            if nm == "涨停集中":
                fb_chips = _build_six_chips(nm, c["ths"], c["rows_plain"]) if c["rows_plain"] else ""
                mid = _build_limitup_visual(zt_text, hhi_text, c["hit"], fallback_chips=fb_chips)
                if not mid:
                    mid = '<div class="rv-psix-empty">%s</div>' % _html_mod.escape(c["hit"])
            else:
                chips = _build_six_chips(nm, c["ths"], c["rows_plain"])
                if chips:
                    mid = '<div class="rv-psix-chips">%s</div>' % chips
                elif re.match(r"^0(?:\D|$)", raw_hit):
                    mid = ""  # 右上角已有「0 命中」，中间不复读「今日无命中」
                else:
                    mid = '<div class="rv-psix-empty">命中 %s（详见下方图/说明）</div>' % _html_mod.escape(raw_hit)

            rule_parts = ["判据：" + c["criteria"]]
            if c["sort"] and c["sort"] != "—":
                rule_parts.append("排序：" + c["sort"])
            if nm == "涨停集中" and hhi_text:
                rule_parts.append(hhi_text)
            rule_html = '<div class="rv-psix-rule">%s</div>' % _html_mod.escape(" · ".join(rule_parts))

            det_html = ""
            if c["tbl_html"]:
                det_html = (
                    '<details class="rv-psix-det"><summary>展开明细（%d 行）</summary>%s</details>'
                    % (len(c["rows_plain"]), c["tbl_html"])
                )
            elif nm == "涨停集中" and zt_text:
                det_html = (
                    '<details class="rv-psix-det"><summary>展开原始说明</summary>'
                    '<p style="margin:6px 0 0;font-size:12px;color:var(--ink-2)">%s</p></details>'
                    % _html_mod.escape(zt_text)
                )

            card_htmls.append(
                '<article class="rv-psix-card %s">'
                '<div class="rv-psix-top"><span class="rv-psix-no">%s</span><b>%s</b>'
                '<span class="rv-psix-cnt">%s</span></div>'
                '%s%s%s</article>'
                % (c["tone"], _html_mod.escape(c["no"]), _html_mod.escape(nm),
                   _html_mod.escape(hit_disp), mid, rule_html, det_html)
            )

        pre_sum = body[:m_sum.start()]
        grid_html = '<div class="rv-psix"><div class="rv-psix-grid">%s</div></div>' % "".join(card_htmls)
        return sec[:body_start] + pre_sum + grid_html + ("\n" + leftover if leftover else "") + sec[body_end:]

    return sec_re.sub(_sec_repl, html)


def _transform_evidence_lists(html):
    """一、二节证据格（板块标签 / 依据 / 动作 裸列表）→ 紧凑型证据格小卡。

    只处理包含「板块标签」且至少 2 项、所有项均以 `<strong>标签</strong>：` 开头的短列表；
    保留全部原始行内富文本，零丢字。
    """
    ul_re = re.compile(r"<ul>([\s\S]*?)</ul>")

    def _repl(m):
        inner = m.group(1)
        if "<ul>" in inner or "<ol>" in inner:
            return m.group(0)
        lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
        if not (2 <= len(lis) <= 4):
            return m.group(0)
        rows = []
        has_tag = False
        for li in lis:
            mm = re.match(r"^\s*(?:<p>)?\s*<strong>([^<]{2,14})</strong>\s*[：:]\s*([\s\S]*?)(?:</p>)?\s*$", li)
            if not mm:
                return m.group(0)
            lb, val_html = mm.group(1).strip(), mm.group(2).strip()
            if lb.startswith("板块标签"):
                has_tag = True
            row_cls = " is-tags" if lb.startswith("板块标签") else (" is-act" if lb.startswith("动作") else "")
            rows.append(
                '<div class="rvp-ev-row%s"><span class="rvp-ev-lb">%s</span>'
                '<div class="rvp-ev-v">%s</div></div>'
                % (row_cls, _html_mod.escape(lb), val_html)
            )
        if not has_tag:
            return m.group(0)
        return '<div class="rvp-ev-card">%s</div>' % "".join(rows)

    return ul_re.sub(_repl, html)


def _transform_kv_tables(html):
    """2 列键值表（表头为「项 | 值」，2~6 行，如四节持仓摘要）→ 横向紧凑摘要带。"""
    pat = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')

    def _repl(m):
        block = m.group(0)
        parsed = _parse_html_table(block)
        if not parsed:
            return block
        ths, rows_plain, rows_raw = parsed
        if ths != ["项", "值"] or not (2 <= len(rows_plain) <= 6):
            return block
        cells = []
        for rp, rr in zip(rows_plain, rows_raw):
            val_inner = re.sub(r"^<td[^>]*>|</td>$", "", rr[1]).strip()
            cells.append(
                '<div class="rvp-kv-cell"><div class="rvp-kv-k">%s</div>'
                '<div class="rvp-kv-v">%s</div></div>'
                % (_html_mod.escape(rp[0]), val_inner)
            )
        return '<div class="rvp-kv-strip">%s</div>' % "".join(cells)

    return pat.sub(_repl, html)


def _enhance_semantic_tables(html):
    """常规表格轻量语义增强（裁决/台账状态 pill + 情景表基准行轻高亮）。"""
    pat = re.compile(r'<div class="table-wrapper"><table>[\s\S]*?</table></div>')

    def _repl(m):
        block = m.group(0)
        hm = re.search(r"<thead[^>]*>([\s\S]*?)</thead>", block)
        bm = re.search(r"<tbody[^>]*>([\s\S]*?)</tbody>", block)
        if not hm or not bm:
            return block
        ths = [_plain_text(x) for x in re.findall(r"<th(?=[\s>])[\s\S]*?</th>", hm.group(1))]
        if not ths:
            return block

        verdict_i = next((i for i, h in enumerate(ths) if h == "裁决"), None)
        ledger_i = next((i for i, h in enumerate(ths) if h == "台账"), None)
        is_scenario = (ths[0] == "情景")
        if verdict_i is None and ledger_i is None and not is_scenario:
            return block

        def _row_sub(rm):
            tr = rm.group(0)
            tr_cls_add = ""
            if is_scenario and "基准" in _plain_text(tr):
                tr_cls_add = "rvp-row-base"
            idx = [0]

            def _td_sub(tm):
                i = idx[0]
                idx[0] += 1
                cell = tm.group(0)
                if i == verdict_i:
                    t = _plain_text(cell)
                    pill_map = {"撤出": "rvp-pill-red", "收紧": "rvp-pill-gold", "保持": "rvp-pill-green"}
                    pcls = pill_map.get(t)
                    if pcls:
                        m_o = re.match(r"<td[^>]*>", cell)
                        return '%s<span class="rvp-pill %s">%s</span></td>' % (
                            m_o.group(0), pcls, _html_mod.escape(t))
                    # 兼容「<strong>收紧</strong> — 贴线，破 22.22 撤」裁决+理由同格写法
                    m_pre = re.match(
                        r"^(<td[^>]*>)\s*(?:<strong>)?(撤出|收紧|保持)(?:</strong>)?(\s*[—\-·：:][\s\S]*)(</td>)$",
                        cell,
                    )
                    if m_pre:
                        return '%s<span class="rvp-pill %s">%s</span>%s%s' % (
                            m_pre.group(1), pill_map[m_pre.group(2)],
                            _html_mod.escape(m_pre.group(2)), m_pre.group(3), m_pre.group(4),
                        )
                elif i == ledger_i:
                    # 给台账单元格内的「未命中 / 命中 / 解除」加轻量语义着色（先替未命中防子串误伤）
                    cell = re.sub(r"<strong>\s*未命中", '<strong><span class="rvp-pill rvp-pill-red">未命中</span>', cell)
                    cell = re.sub(r"<strong>\s*命中\s*</strong>", '<span class="rvp-pill rvp-pill-green">命中</span>', cell)
                    cell = re.sub(r"<strong>\s*解除\s*</strong>", '<span class="rvp-pill rvp-pill-gray">解除</span>', cell)
                return cell

            new_tr = re.sub(r"<td(?=[\s>])[\s\S]*?</td>", _td_sub, tr)
            if tr_cls_add:
                if 'class="' in new_tr[:30]:
                    new_tr = re.sub(r'class="', 'class="%s ' % tr_cls_add, new_tr, count=1)
                else:
                    new_tr = new_tr.replace("<tr", '<tr class="%s"' % tr_cls_add, 1)
            return new_tr

        new_body = re.sub(r"<tr(?=[\s>])[\s\S]*?</tr>", _row_sub, bm.group(1))
        return block[:bm.start(1)] + new_body + block[bm.end(1):]

    return pat.sub(_repl, html)


def _transform_q3_ledger(html):
    """三问下方复盘复核区（今日新挂 / 昨日核销 / 今天真正学到的）→ 正常字号分层卡片。

    原 MD 以普通 blockquote 书写，md2html 赋予 .quote（12.8px 小字）且把列表压进软换行 <p>；
    本变换只识别含「昨日核销」或「今天真正学到的」或「今日新挂」的 .quote 块，零丢字拆成清晰卡片。
    """
    q_re = re.compile(r'<div class="quote">([\s\S]*?)</div>')

    def _repl(m):
        inner = m.group(1)
        if not any(k in inner for k in ("昨日核销", "今天真正学到的", "今日新挂")):
            return m.group(0)
        ps = re.findall(r"<p>([\s\S]*?)</p>", inner)
        if not ps:
            return m.group(0)

        groups = []
        for p in ps:
            lines = [ln.strip() for ln in p.split("\n") if ln.strip()]
            if not lines:
                continue
            head = lines[0]
            head_plain = _plain_text(head)

            # 1) 今日新挂：支持单条/多条（；分隔或换行 - 列表）→ 卡片网格
            if head_plain.startswith("今日新挂"):
                m_h = re.match(r"^(<strong>[^<]+</strong>)\s*[：:]\s*([\s\S]+)$", p.strip())
                if m_h:
                    title_txt = _plain_text(m_h.group(1))
                    body_raw = m_h.group(2).strip()
                    parts = [x.strip() for x in re.split(r"[；;](?=\s*<strong>H\d)", body_raw) if x.strip()]
                    if len(parts) >= 1 and any(re.match(r"^<strong>H\d{6,8}-\d+</strong>", pt) for pt in parts):
                        cards = []
                        for part in parts:
                            m_id = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*([\s\S]*)$", part)
                            if m_id:
                                cards.append(
                                    '<div class="rvp-hang-card"><span class="rvp-hang-id">%s</span>%s</div>'
                                    % (_html_mod.escape(m_id.group(1)), m_id.group(2).strip())
                                )
                            else:
                                cards.append('<div class="rvp-hang-card">%s</div>' % part)
                        groups.append(
                            '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div>'
                            '<div class="rvp-hang-grid">%s</div></div>'
                            % (_html_mod.escape(title_txt), "".join(cards))
                        )
                        continue
                elif len(lines) >= 2:
                    cards = []
                    for ln in lines[1:]:
                        ln_c = re.sub(r"^[-*•]\s+", "", ln)
                        m_id = re.match(r"^<strong>(H\d{6,8}-\d+)</strong>\s*([\s\S]*)$", ln_c)
                        if m_id:
                            cards.append(
                                '<div class="rvp-hang-card"><span class="rvp-hang-id">%s</span>%s</div>'
                                % (_html_mod.escape(m_id.group(1)), m_id.group(2).strip())
                            )
                        else:
                            cards.append('<div class="rvp-hang-card">%s</div>' % ln_c)
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div>'
                        '<div class="rvp-hang-grid">%s</div></div>'
                        % (_html_mod.escape(head_plain), "".join(cards))
                    )
                    continue

            # 2) 昨日核销：拆出 - 开头的每条假设核销卡
            if head_plain.startswith("昨日核销") and len(lines) >= 2:
                m_sub = re.match(r"^昨日核销\s*[（(]([^）)]+)[）)]", head_plain)
                hd_html = '昨日核销' + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else '')
                cards = []
                for ln in lines[1:]:
                    ln_clean = re.sub(r"^[-*•]\s+", "", ln)
                    m_lead = re.match(r"^<strong>([\s\S]*?)</strong>\s*([\s\S]*)$", ln_clean)
                    if m_lead:
                        lead_raw, body_raw = m_lead.group(1).strip(), m_lead.group(2).strip()
                    else:
                        lead_raw, body_raw = ln_clean, ""
                    cls = "is-hit" if "✅" in lead_raw else ("is-miss" if "❌" in lead_raw else "is-void")
                    pill = ""
                    if "✅" in lead_raw:
                        pill = '<span class="rvp-pill rvp-pill-green">命中</span>'
                    elif "❌" in lead_raw:
                        pill = '<span class="rvp-pill rvp-pill-red">未命中</span>'
                    elif "⚪" in lead_raw or "作废" in lead_raw:
                        pill = '<span class="rvp-pill rvp-pill-gray">作废</span>'
                    lead_show = re.sub(r"\s*→\s*(?:✅|❌|⚪)\s*", " · ", lead_raw).strip(" 。")
                    lead_show = re.sub(r"\s*·\s*(?:未命中|命中|作废)\s*$", "", lead_show)
                    lead_show = re.sub(r"\s*·\s*(?:未命中|命中|作废)[，,、\s]*", " · ", lead_show)
                    lead_show = re.sub(r"\s*·\s*[（(]([^）)]+)[）)]\s*$", r" · \1", lead_show)
                    cards.append(
                        '<div class="rvp-ver-card %s">'
                        '<div class="rvp-ver-top">%s<span>%s</span></div>'
                        '%s</div>'
                        % (cls, pill, lead_show,
                           ('<div class="rvp-ver-body">%s</div>' % body_raw) if body_raw else "")
                    )
                groups.append(
                    '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div>'
                    '<div class="rvp-ver-list">%s</div></div>' % (hd_html, "".join(cards))
                )
                continue

            # 3) 今天真正学到的：支持多行 1./2./3. 也支持历史单行「**今天真正学到的**：...」
            if "学到的" in head_plain and len(lines) >= 2:
                m_sub = re.search(r"[（(]([^）)]+)[）)]", head_plain)
                hd_title = re.sub(r"[（(][^）)]+[）)]", "", head_plain).strip()
                hd_html = _html_mod.escape(hd_title) + ((' <small>%s</small>' % _html_mod.escape(m_sub.group(1))) if m_sub else '')
                cards = []
                for idx, ln in enumerate(lines[1:], 1):
                    ln_clean = re.sub(r"^\d+\.\s+", "", ln)
                    m_lead = re.match(r"^<strong>((?:(?!</strong>).)*?)</strong>\s*([\s\S]*)$", ln_clean)
                    if m_lead:
                        t_html, b_html = m_lead.group(1).strip(), m_lead.group(2).strip()
                    else:
                        t_html, b_html = ln_clean, ""
                    cards.append(
                        '<div class="rvp-learn-card">'
                        '<div class="rvp-learn-no">%02d</div>'
                        '<div><div class="rvp-learn-t">%s</div>%s</div></div>'
                        % (idx, t_html, ('<div class="rvp-learn-b">%s</div>' % b_html) if b_html else "")
                    )
                groups.append(
                    '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div>'
                    '<div class="rvp-learn-list">%s</div></div>' % (hd_html, "".join(cards))
                )
                continue
            if "学到的" in head_plain and len(lines) == 1:
                m_one = re.match(r"^\s*<strong>([^<]*学到的[^<]*)</strong>\s*[：:]\s*([\s\S]+)$", p.strip())
                if m_one:
                    groups.append(
                        '<div class="rvp-lg-group"><div class="rvp-lg-hd">%s</div>'
                        '<div class="rvp-learn-list"><div class="rvp-learn-card">'
                        '<div class="rvp-learn-no">01</div><div class="rvp-learn-b">%s</div>'
                        '</div></div></div>'
                        % (_html_mod.escape(_plain_text(m_one.group(1))), m_one.group(2).strip())
                    )
                    continue

            # 兜底：保留未匹配到的段落，零丢字
            groups.append('<div class="rvp-ver-body">%s</div>' % p)

        if not groups:
            return m.group(0)
        return '<div class="rvp-ledger" aria-label="三问假设核销与复盘总结">%s</div>' % "".join(groups)

    return q_re.sub(_repl, html)


def _extract_four_tiers_bar(text):
    """从「散户 vs 主力」段落提取四档净额（超大单/大单/中单/小单）→ 4 格迷你对称条。"""
    specs = (
        ("超大单", r"超大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("大单",   r"(?<!超)大单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("中单",   r"中单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
        ("小单",   r"小单\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?)"),
    )
    vals = []
    for nm, pat in specs:
        m = re.search(pat, text)
        if not m:
            return ""
        v = _parse_float(m.group(1))
        if v is None:
            return ""
        vals.append((nm, v, m.group(1)))
    vmax = max([abs(v) for _, v, _ in vals] + [1.0])
    items = []
    for nm, v, raw_s in vals:
        cls = "rvp-up" if v > 0 else ("rvp-dn" if v < 0 else "")
        bcls = "p" if v > 0 else "n"
        bw = max(4.0, min(49.0, abs(v) / vmax * 48.0))
        items.append(
            '<div class="rvp-tier-it">'
            '<div class="rvp-tier-top"><span>%s</span><b class="%s">%s 亿</b></div>'
            '<div class="rvp-tier-tr"><div class="rvp-tier-bar %s" style="width:%.1f%%"></div></div>'
            '</div>' % (nm, cls, _html_mod.escape(raw_s), bcls, bw)
        )
    return '<div class="rvp-tiers" aria-label="四档资金净流向">%s</div>' % "".join(items)


def _transform_fund_layers(html):
    """0.2 资金主体三层（扁平长 <ul>）→ 三张结构化资金卡片 + 四档对称条。

    兼容 `<h3>...资金主体...</h3>`（含内联标签）与 `<p><strong>资金主体...</strong>...</p>`，
    自动剥离 <li> 内层 <p>，按数值正负自动标「净申购 / 净赎回」，兼容「散户/小单」汇总写法。
    """
    sec_re = re.compile(
        r"((?:<h3>[\s\S]*?资金主体[\s\S]*?</h3>|<p>\s*<strong>[^<]*资金主体[^<]*</strong>[\s\S]*?</p>)\s*)"
        r"<ul>([\s\S]*?)</ul>"
    )

    def _repl(m):
        h3, ul_inner = m.group(1), m.group(2)
        raw_lis = re.findall(r"<li>([\s\S]*?)</li>", ul_inner)
        if len(raw_lis) < 3:
            return m.group(0)
        lis = [re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", x.strip()) for x in raw_lis]

        # 按三大资金主体重新归组（处理 Markdown 2 空格缩进被压平的问题）
        layers = []
        anchors = (
            ("01", "t-etf", ("宽基 ETF", "宽基ETF", "ETF 份额")),
            ("02", "t-margin", ("两融",)),
            ("03", "t-flow", ("散户", "主力", "四档")),
        )
        for li in lis:
            pt = _plain_text(li)
            hit = None
            for no, tcls, kws in anchors:
                if any(pt.startswith(k) for k in kws):
                    hit = (no, tcls)
                    break
            if hit:
                m_head = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li)
                title = _plain_text(m_head.group(1)) if m_head else pt.split("：")[0]
                first_body = m_head.group(2).strip() if m_head else li
                layers.append({"no": hit[0], "cls": hit[1], "title": title, "lead": first_body, "subs": []})
            elif layers:
                layers[-1]["subs"].append(li)
            else:
                return m.group(0)

        if len(layers) < 2:
            return m.group(0)

        cards = []
        for lay in layers:
            lead_plain = _plain_text(lay["lead"])
            # 提取顶行主数字摘要
            sum_html = ""
            if lay["cls"] == "t-etf":
                ms = re.search(r"(净申购|净赎回|净申赎)?\s*([+＋\-−－–]?\d[\d,]*(?:\.\d+)?\s*亿份)", lead_plain)
                if ms:
                    val = ms.group(2).strip()
                    vnum = _parse_float(val)
                    vcls = _signed_cls(vnum)
                    if vnum is not None and vnum < 0:
                        dir_lb = "净赎回"
                    elif vnum is not None and vnum > 0:
                        dir_lb = "净申购"
                    else:
                        dir_lb = (ms.group(1) or "净申赎")
                    sum_html = '%s <b class="%s">%s</b>' % (dir_lb, vcls, _html_mod.escape(val))
            elif lay["cls"] == "t-margin":
                m_bal = re.search(r"融资余额\s*([\d,]+(?:\.\d+)?\s*亿[^、，,]*)", lead_plain)
                m_chg = re.search(r"日变\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lead_plain)
                bits = []
                if m_bal:
                    bits.append(_html_mod.escape(m_bal.group(1).strip()))
                if m_chg:
                    vc = _signed_cls(_parse_float(m_chg.group(1)))
                    bits.append('日变 <b class="%s">%s</b>' % (vc, _html_mod.escape(m_chg.group(1))))
                sum_html = " · ".join(bits)
            elif lay["cls"] == "t-flow":
                m_main = re.search(r"主力净\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lead_plain)
                m_ret = re.search(r"(散户|小单)(?:净|接刀)\s*([+＋\-−－–]\d[\d,]*(?:\.\d+)?\s*亿)", lead_plain)
                bits = []
                if m_main:
                    vc = _signed_cls(_parse_float(m_main.group(1)))
                    bits.append('主力 <b class="%s">%s</b>' % (vc, _html_mod.escape(m_main.group(1))))
                if m_ret:
                    vc = _signed_cls(_parse_float(m_ret.group(2)))
                    bits.append('%s <b class="%s">%s</b>' % (m_ret.group(1), vc, _html_mod.escape(m_ret.group(2))))
                sum_html = " · ".join(bits)

            tiers_html = _extract_four_tiers_bar(lead_plain) if lay["cls"] == "t-flow" else ""

            rows_html = []
            # 主段正文
            rows_html.append(
                '<div class="rvp-fund-row"><span class="rvp-fund-lb">概况</span>'
                '<div class="rvp-fund-v">%s</div></div>' % lay["lead"]
            )
            # 子段自动拆标签（上限放宽至 14 字，避免长标签误归「读法」）
            for sub in lay["subs"]:
                m_lb = re.match(r"^\s*(?:<strong>)?([^<：:]{2,14})(?:</strong>)?\s*[：:]\s*([\s\S]*)$", sub)
                if m_lb:
                    lb = _plain_text(m_lb.group(1))
                    val = m_lb.group(2).strip()
                    is_read = ("读法" in lb or "结论" in lb)
                    rcls = " is-read" if is_read else ""
                    rows_html.append(
                        '<div class="rvp-fund-row%s"><span class="rvp-fund-lb">%s</span>'
                        '<div class="rvp-fund-v">%s</div></div>'
                        % (rcls, _html_mod.escape(lb), val)
                    )
                else:
                    rows_html.append(
                        '<div class="rvp-fund-row is-read"><span class="rvp-fund-lb">读法</span>'
                        '<div class="rvp-fund-v">%s</div></div>' % sub
                    )

            cards.append(
                '<article class="rvp-fund-card %s">'
                '<div class="rvp-fund-hd"><span class="rvp-fund-no">%s</span><b>%s</b>'
                '%s</div>%s<div class="rvp-fund-rows">%s</div></article>'
                % (lay["cls"], lay["no"], _html_mod.escape(lay["title"]),
                   ('<span class="rvp-fund-sum">%s</span>' % sum_html) if sum_html else "",
                   tiers_html, "".join(rows_html))
            )

        return h3 + '<div class="rvp-fund-wrap">%s</div>' % "".join(cards)

    return sec_re.sub(_repl, html)


def _news_verdict_pill(verify_text):
    """从资金验证段落里提取简短定性标签（否定词必须先于「认账」，防止极性反转）。"""
    t = _plain_text(verify_text)
    if any(k in t for k in ("没有认账", "没认账", "未认账", "不认账", "无资金响应", "没有响应")):
        return '<span class="rvp-pill rvp-pill-gray">未认账</span>'
    if any(k in t for k in ("利好彻底兑现", "利好兑现")):
        return '<span class="rvp-pill rvp-pill-gold">利好兑现</span>'
    if "只走了前半段" in t or "钱没来" in t or "利空出尽" in t:
        return '<span class="rvp-pill rvp-pill-gold">价涨钱走 · 利空出尽</span>' if "钱没来" in t else '<span class="rvp-pill rvp-pill-gold">利空出尽</span>'
    if "提前定价" in t or "提前布局" in t:
        return '<span class="rvp-pill rvp-pill-green">提前定价</span>'
    if "方向上是一致的" in t or "方向一致" in t:
        return '<span class="rvp-pill rvp-pill-gold">方向一致 · 待验</span>'
    if "认账" in t:
        return '<span class="rvp-pill rvp-pill-red">资金认账</span>'
    return ""


def _transform_news_section(html):
    """三、消息面与驱动 → 核心驱动事件卡片流 + 盘后增量双列速览卡。

    严禁跨 </strong> 截断标题（修复 11-19 标签不配平 Bug），兼容多行 `→ 受益链/议题/...` 轨道与尾注标题行。
    """
    sec_re = re.compile(r'<section class="sec[^"]*tone-news">[\s\S]*?</section>')

    def _sec_repl(sm):
        sec = sm.group(0)

        # 1) 核心驱动 <ul>/<ol> → 驱动事件卡片流（容忍 </strong> 后带 —— 尾注）
        drv_re = re.compile(r"(<p>\s*<strong>[^<]*核心驱动[^<]*</strong>[^<]*</p>\s*)<(ul|ol)>([\s\S]*?)</\2>")

        def _drv_repl(dm):
            hd, inner = dm.group(1), dm.group(3)
            lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
            if not lis:
                return dm.group(0)
            cards = []
            for idx, li in enumerate(lis, 1):
                body = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
                # 拆分「资金验证」
                m_ver = re.search(r"→\s*资金验证\s*[：:]\s*([\s\S]+)$", body)
                verify_html = m_ver.group(1).strip() if m_ver else ""
                before_ver = body[:m_ver.start()].strip() if m_ver else body

                # 拆分「传导链 / 受益链 / 受损链 / 影响链」或换行后的子行箭头（不劈标题内 100%→80%）
                chain_lb = "传导链"
                m_ch = re.search(r"→\s*(传导链|受益链|受损链|影响链)\s*[：:]\s*([\s\S]+)$", before_ver)
                if m_ch:
                    chain_lb = m_ch.group(1)
                    chain_html = m_ch.group(2).strip()
                    event_html = before_ver[:m_ch.start()].strip()
                else:
                    m_nl = re.search(r"\n\s*→\s*([\s\S]+)$", before_ver)
                    if m_nl:
                        chain_lb = "拆解"
                        chain_html = m_nl.group(1).strip()
                        event_html = before_ver[:m_nl.start()].strip()
                    else:
                        m_ch2 = re.search(r"(</strong>)\s*→\s*([\s\S]+)$", before_ver)
                        if m_ch2:
                            chain_html = m_ch2.group(2).strip()
                            event_html = before_ver[:m_ch2.end(1)].strip()
                        else:
                            chain_html = ""
                            event_html = before_ver

                # 严格不允许跨 </strong> 匹配，防 11-19 多处 <strong> 导致标签不配平
                m_ev = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]+)$", event_html)
                if m_ev:
                    ev_title = m_ev.group(1).strip()
                    ev_detail = m_ev.group(2).strip()
                else:
                    m_pure = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*$", event_html)
                    ev_title = m_pure.group(1).strip() if m_pure else event_html.strip()
                    ev_detail = ""

                pill = _news_verdict_pill(verify_html or chain_html)
                tracks = []
                if ev_detail:
                    tracks.append(
                        '<div class="rvp-news-tr"><span class="rvp-news-lb">明细</span>'
                        '<div class="rvp-news-v">%s</div></div>' % ev_detail
                    )
                if chain_html:
                    # 若拆解块内含多行 →，替换成柔和换行便于阅读
                    ch_fmt = re.sub(r"\n\s*→\s*", "<br>→ ", chain_html)
                    tracks.append(
                        '<div class="rvp-news-tr"><span class="rvp-news-lb">%s</span>'
                        '<div class="rvp-news-v">%s</div></div>' % (_html_mod.escape(chain_lb), ch_fmt)
                    )
                if verify_html:
                    tracks.append(
                        '<div class="rvp-news-tr is-verify"><span class="rvp-news-lb">资金验证</span>'
                        '<div class="rvp-news-v">%s</div></div>' % verify_html
                    )
                cards.append(
                    '<article class="rvp-news-card">'
                    '<div class="rvp-news-top"><span class="rvp-news-no">%02d</span>'
                    '<div class="rvp-news-title">%s</div>%s</div>'
                    '%s</article>'
                    % (idx, ev_title, pill,
                       ('<div class="rvp-news-tracks">%s</div>' % "".join(tracks)) if tracks else "")
                )
            return hd + '<div class="rvp-news-list">%s</div>' % "".join(cards)

        sec = drv_re.sub(_drv_repl, sec, count=1)

        # 2) 盘后增量 <ul> → 2×2 卡片网格（容忍 </strong> 后带短尾注）
        post_re = re.compile(r"(<p>\s*<strong>[^<]*盘后增量[^<]*</strong>[^<]*</p>\s*)<ul>([\s\S]*?)</ul>")

        def _post_repl(pm):
            hd, inner = pm.group(1), pm.group(2)
            lis = re.findall(r"<li>([\s\S]*?)</li>", inner)
            if len(lis) < 2:
                return pm.group(0)
            cards = []
            for li in lis:
                li_clean = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
                mm = re.match(r"^\s*<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", li_clean)
                if mm:
                    cards.append(
                        '<div class="rvp-post-card"><div class="rvp-post-k">%s</div>'
                        '<div class="rvp-post-v">%s</div></div>'
                        % (_html_mod.escape(_plain_text(mm.group(1))), mm.group(2).strip())
                    )
                else:
                    cards.append('<div class="rvp-post-card"><div class="rvp-post-v">%s</div></div>' % li_clean)
            return hd + '<div class="rvp-post-grid">%s</div>' % "".join(cards)

        sec = post_re.sub(_post_repl, sec, count=1)
        return sec

    return sec_re.sub(_sec_repl, html)


def _transform_watch_and_check(html):
    """五、明日盯盘重点 → 盯盘开关卡；七、收尾自查（同时兼容 <ol>/<ul>）→ 分项自查卡。

    单条未加粗标题时就地降级，不再连坐整节退回裸列表。
    """
    def _split_lead_li(li):
        body = re.sub(r"^\s*<p>([\s\S]*)</p>\s*$", r"\1", li.strip())
        m = re.match(r"^\s*(⭐\s*)?<strong>((?:(?!</strong>).)*?)</strong>\s*[：:]\s*([\s\S]*)$", body)
        if m:
            return bool(m.group(1)), m.group(2).strip(), m.group(3).strip()
        return ("⭐" in body[:6]), "", body

    # 1) 五、明日盯盘重点
    watch_re = re.compile(r'<section class="sec[^"]*tone-watch">[\s\S]*?</section>')

    def _w_repl(sm):
        sec = sm.group(0)
        ol_re = re.compile(r"<(ol|ul)>([\s\S]*?)</\1>")

        def _ol_sub(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2):
                return om.group(0)
            lis = re.findall(r"<li>([\s\S]*?)</li>", om.group(2))
            if not lis:
                return om.group(0)
            cards = []
            for idx, li in enumerate(lis, 1):
                is_star, title_h, body_h = _split_lead_li(li)
                if title_h and "⭐" in title_h:
                    is_star = True
                    title_h = title_h.replace("⭐", "").strip()
                cls = " is-star" if is_star else ""
                pill = '<span class="rvp-pill rvp-pill-red" style="margin-left:auto">核心开关</span>' if is_star else ""
                if title_h:
                    cards.append(
                        '<article class="rvp-watch-card%s">'
                        '<div class="rvp-watch-top"><span class="rvp-watch-no">%02d</span>'
                        '<div class="rvp-watch-title">%s</div>%s</div>'
                        '<div class="rvp-watch-body">%s</div></article>'
                        % (cls, idx, title_h, pill, body_h)
                    )
                else:
                    body_clean = body_h.replace("⭐", "").strip() if is_star else body_h
                    cards.append(
                        '<article class="rvp-watch-card%s">'
                        '<div class="rvp-watch-top"><span class="rvp-watch-no">%02d</span>'
                        '<div class="rvp-watch-title">观察项 %02d</div>%s</div>'
                        '<div class="rvp-watch-body">%s</div></article>'
                        % (cls, idx, idx, pill, body_clean)
                    )
            return '<div class="rvp-watch-list">%s</div>' % "".join(cards)

        return ol_re.sub(_ol_sub, sec, count=1)

    html = watch_re.sub(_w_repl, html)

    # 2) 七、收尾自查（同时兼容 <ol> 与历史 <ul>）
    check_re = re.compile(r'<section class="sec[^"]*tone-check">[\s\S]*?</section>')

    def _c_repl(sm):
        sec = sm.group(0)
        list_re = re.compile(r"<(ol|ul)>([\s\S]*?)</\1>")

        def _list_sub(om):
            if "<ul>" in om.group(2) or "<ol>" in om.group(2):
                return om.group(0)
            lis = re.findall(r"<li>([\s\S]*?)</li>", om.group(2))
            if not lis:
                return om.group(0)
            cards = []
            for idx, li in enumerate(lis, 1):
                _star, title_h, body_h = _split_lead_li(li)
                tp = _plain_text(title_h or body_h[:40])
                if "⚠" in tp or "故障" in tp:
                    cls = " is-err"
                elif any(k in tp for k in ("缺口", "存疑", "过期", "缺失")):
                    cls = " is-warn"
                elif any(k in tp for k in ("认识", "待办", "新增")):
                    cls = " is-note"
                else:
                    cls = ""
                if title_h:
                    cards.append(
                        '<article class="rvp-check-card%s">'
                        '<div class="rvp-check-hd"><span class="rvp-check-no">%02d</span>'
                        '<span>%s</span></div>'
                        '<div class="rvp-check-body">%s</div></article>'
                        % (cls, idx, title_h, body_h)
                    )
                else:
                    cards.append(
                        '<article class="rvp-check-card%s">'
                        '<div class="rvp-check-hd"><span class="rvp-check-no">%02d</span>'
                        '<span>自查项 %02d</span></div>'
                        '<div class="rvp-check-body">%s</div></article>'
                        % (cls, idx, idx, body_h)
                    )
            return '<div class="rvp-check-list">%s</div>' % "".join(cards)

        return list_re.sub(_list_sub, sec, count=1)

    return check_re.sub(_c_repl, html)


# ---------------------------------------------------------------- 三、渲染回调
def render_paper(pick) -> dict:
    """source.render_cached 注入的渲染回调（纸面，旧端 _paper_review_renderer）。

    返回 dict（供缓存/降级包装）：
        {date, file, title, html, masthead, footer, css, paper, mtime_ns, charts}

    · 只读 pick.path（UTF-8）与 report.css 唯一源；**不写任何文件**。
    · MD 读不到 / CSS 派生失败 / 管线未产出 → **抛 RuntimeError**，由 render_cached
      捕获降级（保留上一份成功内容 + degraded=True，不 500）。
    · 纸面不出面板深色图：charts 两键置 None。
    """
    try:
        with open(pick.path, encoding="utf-8") as f:
            md_text = f.read()
    except OSError as exc:
        raise RuntimeError("复盘 MD 读取失败: %s: %s" % (type(exc).__name__, exc)) from exc
    css = _paper_scope_css()
    if not css:
        raise RuntimeError("纸面 CSS 派生失败（report.css 缺失或作用域自检未过）")
    title, masthead, html, footer = _paper_pipeline(md_text, os.path.dirname(pick.path))
    html = _merge_sector_front_back(html)   # 2026-10-10 主人指定：前排/退潮两表→单表双栏（展示层后处理）
    html = _transform_key_metrics(html)     # 2026-11-23 主人委托：〇、关键数→KPI 仪表条
    html = _transform_index_seesaw(html)    # 2026-11-23 主人委托：指数对照表→零轴双向涨跌条 + 折叠原表
    html = _transform_appendix_six(html)    # 2026-11-23 主人委托：附录 A 六格→2×3 卡片 + 折叠明细
    html = _transform_evidence_lists(html)  # 2026-11-23 全局排版：一、二节证据格→紧凑小卡
    html = _transform_kv_tables(html)       # 2026-11-23 全局排版：2 列键值表→横向摘要条
    html = _enhance_semantic_tables(html)   # 2026-11-23 全局排版：裁决/台账徽章 + 基准情景高亮
    html = _transform_q3_ledger(html)       # 2026-11-23 文字墙重做：三问新挂/核销/学到的→分层卡片
    html = _transform_fund_layers(html)     # 2026-11-23 文字墙重做：0.2 资金主体三层→三张卡+四档条
    html = _transform_news_section(html)    # 2026-11-23 文字墙重做：三、消息面→驱动卡+盘后双列卡
    html = _transform_watch_and_check(html) # 2026-11-23 文字墙收口：五、明日盯盘开关卡 + 七、收尾自查卡
    return {
        "date": pick.date,
        "file": os.path.basename(pick.path),
        "title": title or os.path.basename(pick.path),
        "html": html,
        "masthead": masthead,
        "footer": footer,
        "css": css,
        "paper": True,
        "mtime_ns": pick.mtime_ns,
        "charts": {"swimlane": None, "track": None},
    }
