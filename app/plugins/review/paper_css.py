# -*- coding: utf-8 -*-
"""review 纸面模式 CSS 作用域化与 SVG 内联。"""
from __future__ import annotations

import hashlib
import os
import re

_PAPER_SCOPE = "#panel-review .rv-paper"

_PAPER_SHIELD = (
    "\n/* ===== 面板兼容垫片（自动生成，非 report.css 副本）===== */\n"
    "%(s)s header.masthead{ display:block; margin:0; }\n"
    "%(s)s section{ display:block; }\n"
    "%(s)s figure.chart svg{ display:block; width:100%%; height:auto; max-width:100%%;"
    " min-width:var(--chart-min); margin:0 auto; }\n"
    "%(s)s .doc{ --rv-col: min(100%%, 56rem); }\n"
    "%(s)s .doc p, %(s)s .doc li, %(s)s .doc dd,\n"
    "%(s)s .doc blockquote, %(s)s .doc .quote, %(s)s .doc .takeaway, %(s)s .doc .alert,\n"
    "%(s)s .doc .keycard, %(s)s .doc .warning, %(s)s .doc .highlight, %(s)s .doc .bi dd,\n"
    "%(s)s .doc h1, %(s)s .doc h2, %(s)s .doc h3, %(s)s .doc h4, %(s)s .doc hr, %(s)s .doc .sec-h,\n"
    "%(s)s .doc .table-wrapper, %(s)s .doc .tbl, %(s)s .doc figure.chart, %(s)s .doc .rv-chart{\n"
    "  max-width: var(--rv-col); }\n"
    "%(s)s .sec{ padding: 20px 0 6px; }\n"
    "%(s)s .sec.sec--major{ background: transparent; box-shadow: none; margin: 0;"
    " padding: 22px 0 8px; border-top: 2px solid var(--ink); }\n"
    "%(s)s .tone-q3{ --tone:#B3322A; --mk-wb:4px; --mk-hb:16px; --mk-r:1px; }\n"
    "%(s)s .sec-h{ margin: 0 0 11px; }\n"
    "%(s)s .s-t{ font-size: 18px; }\n"
    "%(s)s .sec--major .s-t{ font-size: 19px; }\n"
    "%(s)s h3{ margin: 18px 0 8px; font-size: 15px; }\n"
    "%(s)s p{ margin: 7px 0; line-height: 1.72; }\n"
    "%(s)s ul, %(s)s ol{ margin: 7px 0 8px 2px; }\n"
    "%(s)s hr{ margin: 20px 0; }\n"
    "%(s)s .mh-band{ padding: 15px var(--pad-x) 14px; }\n"
    "%(s)s .mh-title{ font-size: 22px; margin-top: 8px; }\n"
    "%(s)s .mh-foot{ margin-top: 6px; }\n"
    "%(s)s .brief{ padding: 9px var(--pad-x) 10px; }\n"
    "%(s)s .doc .rv-chart{ background: var(--paper-2); border: 1px solid var(--rule);"
    " border-radius: 4px; padding: 12px 14px; margin: 14px 0 16px; }\n"
    "%(s)s table{ min-width: 0; font-size: 13px; }\n"
    "%(s)s thead th{ padding: 7px 10px; font-size: 12px; }\n"
    "%(s)s tbody td{ padding: 7px 10px; line-height: 1.56; }\n"
    "%(s)s table.rv-tb-merge{ min-width: 720px; font-size: 12.5px; }\n"
    "%(s)s table.rv-tb-merge .tb-divide{ border-left: 2px solid var(--rule-2); }\n"
    "%(s)s table.rv-tb-merge tr.tb-grp th{ text-align:center; font-size:12px; letter-spacing:.06em; }\n"
    "%(s)s table.rv-tb-merge th.tb-front{ color:#F2EFE9; background:var(--ink); }\n"
    "%(s)s table.rv-tb-merge th.tb-back{ color:#F2EFE9; background:#4A2E2C; }\n"
    "%(s)s table.rv-tb-merge td{ padding:5px 8px; line-height:1.45; }\n"
    "%(s)s .takeaway{ font-size:18px; line-height:1.68; padding:13px 18px;"
    " margin:0 0 10px; border-left-width:4px; border-radius:0 5px 5px 0; }\n"
    "%(s)s .keycard{ font-size:15.5px; line-height:1.68; padding:11px 15px;"
    " margin:0 0 10px; border-left-width:4px; border-radius:0 5px 5px 0; }\n"
    "%(s)s .alert{ font-size:16px; line-height:1.68; padding:11px 15px;"
    " margin:0 0 14px; border-left-width:4px; border-radius:0 5px 5px 0; }\n"
    "%(s)s .doc > .takeaway:first-child{ margin-top:16px; }\n"
    "%(s)s .rvp-hero{ margin:14px 0 8px; max-width:var(--rv-col); display:flex;"
    " flex-direction:column; gap:10px; }\n"
    "%(s)s .rvp-hero .takeaway, %(s)s .rvp-hero .keycard, %(s)s .rvp-hero .alert{"
    " margin:0; max-width:none; box-shadow:0 1px 3px rgba(20,24,29,.04); }\n"
    "%(s)s .rvp-hero-sub{ display:grid; grid-template-columns:minmax(0,1.32fr) minmax(0,1fr);"
    " gap:10px; align-items:stretch; }\n"
    "%(s)s .rvp-tri-hd{ font-size:13.5px; font-weight:700; color:var(--blue); margin-bottom:6px; }\n"
    "%(s)s .rvp-tri-list{ list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:5px; }\n"
    "%(s)s .rvp-tri-list > li{ padding:5px 0 0; margin:0; border-top:1px dotted #D5DFEA;"
    " display:grid; grid-template-columns:24px minmax(0,1fr); gap:6px; align-items:baseline;"
    " font-size:13.5px; line-height:1.62; color:var(--ink-2); }\n"
    "%(s)s .rvp-tri-list > li::before{ display:none; }\n"
    "%(s)s .rvp-tri-list > li:first-child{ border-top:none; padding-top:0; }\n"
    "%(s)s .rvp-tri-no{ font-family:var(--mono); font-size:11px; font-weight:700; color:var(--blue); }\n"
    "%(s)s .sheet{ max-width: calc(56rem + var(--pad-x) * 2);"
    " margin-left:auto; margin-right:auto; }\n"
    "%(s)s .brief .bi dd{ max-width: none; }\n"
    "%(s)s .brief .bi dt{ font-size:11px; color:var(--ink-3); }\n"
    "%(s)s .brief .bi dd{ font-size:11.8px; line-height:1.56; color:var(--ink-3); }\n"
    "%(s)s .brief-notes{ grid-column: 1 / -1; margin-top: 2px; padding-top: 8px;"
    " border-top: 1px dotted var(--rule-2); font-size: 11.5px; line-height: 1.62;"
    " color: var(--ink-3); }\n"
    "%(s)s .brief-notes p{ margin: 0; }\n"
    "%(s)s .brief-notes p + p{ margin-top: 4px; }\n"
    "%(s)s .meta{ font-size:11.8px; line-height:1.6; color:var(--ink-3); margin:10px 0; }\n"
    "%(s)s .meta p{ margin: 0; }\n"
    "%(s)s table thead th{ background:#F2EFE9; color:var(--ink); border-top:2px solid var(--ink);"
    " border-bottom:1px solid var(--rule-2); font-weight:600; }\n"
    "%(s)s table.rv-tb-merge th.tb-front{ background:#FBEFEC; color:var(--up);"
    " border-top:2px solid var(--up); }\n"
    "%(s)s table.rv-tb-merge th.tb-back{ background:#EAF4EF; color:var(--down);"
    " border-top:2px solid var(--down); }\n"
    "%(s)s .rvp-up{ display:inline; background:transparent; border:none; padding:0; box-shadow:none;"
    " color:var(--up); font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-prose-card{ max-width:var(--rv-col); margin:10px 0 12px; padding:11px 15px;"
    " background:var(--paper-2); border:1px solid var(--rule); border-left:3px solid var(--blue);"
    " border-radius:0 5px 5px 0; }\n"
    "%(s)s .rvp-prose-lead{ font-size:14.2px; font-weight:600; line-height:1.68; color:var(--ink);"
    " margin:0 0 8px; }\n"
    "%(s)s .rvp-prose-list{ list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:6px; }\n"
    "%(s)s .rvp-prose-list > li{ margin:0; padding:5px 0 0 14px; border-top:1px dotted var(--rule);"
    " position:relative; font-size:13.5px; line-height:1.72; color:var(--ink-2); }\n"
    "%(s)s .rvp-prose-list > li::before{ content:'·'; position:absolute; left:2px; top:5px;"
    " color:var(--blue); font-weight:700; }\n"
    "%(s)s .rvp-prose-list > li:first-child{ border-top:none; padding-top:0; }\n"
    "%(s)s .rvp-prose-list > li:first-child::before{ top:0; }\n"
    "%(s)s .rvp-dn{ display:inline; background:transparent; border:none; padding:0; box-shadow:none;"
    " color:var(--down); font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-pill{ display:inline-block; font-size:11.5px; font-weight:600; line-height:1.45;"
    " padding:1px 7px; border-radius:3px; white-space:nowrap; }\n"
    "%(s)s .rvp-pill-red{ background:var(--up-bg); color:var(--up); }\n"
    "%(s)s .rvp-pill-green{ background:var(--down-bg); color:var(--down); }\n"
    "%(s)s .rvp-pill-gold{ background:#FBF5E6; color:var(--gold); }\n"
    "%(s)s .rvp-pill-gray{ background:var(--paper-3); color:var(--ink-3); }\n"
    "%(s)s tr.rvp-row-base{ background:#FDF8F3; }\n"
    "%(s)s tr.rvp-row-base td:first-child{ border-left:3px solid var(--accent); }\n"
    "%(s)s table.rvp-q3-tbl th:nth-child(1){ width:34px; text-align:center; }\n"
    "%(s)s table.rvp-q3-tbl td:nth-child(1){ text-align:center; font-family:var(--mono); font-weight:700; }\n"
    "%(s)s table.rvp-q3-tbl th:nth-child(2){ width:24%%; }\n"
    "%(s)s table.rvp-q3-tbl th:nth-child(3){ width:33%%; }\n"
    "%(s)s table.rvp-q3-tbl th:nth-child(4){ width:23%%; }\n"
    "%(s)s table.rvp-q3-tbl th:nth-child(5){ width:17%%; }\n"
    "%(s)s .rvp-q3-ref{ white-space:nowrap; display:inline-flex; align-items:center; gap:4px; }\n"
    "%(s)s .rv-kpi-bar{ display:grid; grid-template-columns:repeat(auto-fit,minmax(168px,1fr));"
    " gap:8px; margin:12px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rv-kpi-bar[data-n='5']{ grid-template-columns:repeat(6,minmax(0,1fr)); }\n"
    "%(s)s .rv-kpi-bar[data-n='5'] .rv-kpi-item:nth-child(-n+3){ grid-column:span 2; }\n"
    "%(s)s .rv-kpi-bar[data-n='5'] .rv-kpi-item:nth-child(n+4){ grid-column:span 3; }\n"
    "%(s)s .rv-kpi-item{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-top:2px solid var(--rule-2); border-radius:4px; padding:10px 12px; min-width:0; }\n"
    "%(s)s .rv-kpi-item[data-tone='bull']{ border-top-color:var(--up); }\n"
    "%(s)s .rv-kpi-item[data-tone='bear']{ border-top-color:var(--down); }\n"
    "%(s)s .rv-kpi-grp{ white-space:nowrap; display:inline-block; }\n"
    "%(s)s .rv-kpi-k{ font-size:11px; color:var(--ink-3); letter-spacing:.03em; line-height:1.35; }\n"
    "%(s)s .rv-kpi-v{ font-family:var(--mono); font-size:14.5px; font-weight:700; color:var(--ink);"
    " font-variant-numeric:tabular-nums; margin-top:3px; line-height:1.35; }\n"
    "%(s)s .rv-kpi-v .rv-kpi-tag{ font-size:11.5px; font-weight:600; margin-left:3px; }\n"
    "%(s)s .rv-kpi-s{ font-size:11.5px; color:var(--ink-3); margin-top:4px; line-height:1.45;"
    " font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rv-kpi-s strong{ font-weight:600; color:var(--ink-2); }\n"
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
    "%(s)s .rv-psix{ margin:10px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rv-psix-grid{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px;"
    " align-items:stretch; }\n"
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
    " padding-top:5px; margin-top:auto; line-height:1.55; }\n"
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
    "%(s)s .rvp-kv-strip{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr));"
    " gap:8px; margin:10px 0 14px; max-width:var(--rv-col); }\n"
    "%(s)s .rvp-kv-cell{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-radius:4px; padding:8px 11px; min-width:0; }\n"
    "%(s)s .rvp-kv-k{ font-size:11px; color:var(--ink-3); line-height:1.35; }\n"
    "%(s)s .rvp-kv-v{ font-size:13px; font-weight:600; color:var(--ink); margin-top:2px;"
    " line-height:1.5; font-variant-numeric:tabular-nums; }\n"
    "%(s)s .rvp-ledger{ margin:14px 0 18px; max-width:var(--rv-col); display:flex;"
    " flex-direction:column; gap:14px; }\n"
    "%(s)s .rvp-ledger + .rvp-ledger{ margin-top:-4px; }\n"
    "%(s)s .rvp-lg-group{ display:flex; flex-direction:column; gap:8px; }\n"
    "%(s)s .rvp-lg-hd{ display:flex; align-items:center; gap:8px; font-size:13.5px;"
    " font-weight:700; color:var(--ink); padding-bottom:4px; border-bottom:1px solid var(--rule); }\n"
    "%(s)s .rvp-lg-hd small{ font-size:12px; font-weight:500; color:var(--ink-3); }\n"
    "%(s)s .rvp-hang-grid{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:8px; }\n"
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
    "%(s)s .rvp-act-strip{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:9px;"
    " margin:10px 0 16px; max-width:var(--rv-col); }\n"
    "%(s)s .rvp-act-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-top:3px solid var(--blue); border-radius:4px; padding:9px 12px; min-width:0; }\n"
    "%(s)s .rvp-act-card.t-do{ border-top-color:var(--accent); }\n"
    "%(s)s .rvp-act-card.t-no{ border-top-color:var(--ink-3); }\n"
    "%(s)s .rvp-act-card.t-check{ border-top-color:var(--gold); }\n"
    "%(s)s .rvp-act-hd{ font-size:12px; font-weight:700; color:var(--ink); margin-bottom:4px; }\n"
    "%(s)s .rvp-act-card.t-do .rvp-act-hd{ color:var(--accent); }\n"
    "%(s)s .rvp-act-card.t-check .rvp-act-hd{ color:var(--gold); }\n"
    "%(s)s .rvp-act-bd{ font-size:13px; line-height:1.64; color:var(--ink-2); }\n"
    "%(s)s .rvp-post-hd{ font-size:13px; font-weight:700; color:var(--blue); margin:12px 0 6px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-check-grp-hd{ font-size:12.5px; font-weight:700; color:var(--ink); margin:4px 0 0;"
    " padding:2px 0; border-bottom:1px solid var(--rule); }\n"
    "%(s)s .rvp-check-grp-hd.is-err{ color:var(--accent); }\n"
    "%(s)s .rvp-check-grp-hd.is-warn{ color:var(--gold); }\n"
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
    "%(s)s .rvp-watch-list{ display:flex; flex-direction:column; gap:9px; margin:10px 0 14px;"
    " max-width:var(--rv-col); }\n"
    "%(s)s .rvp-watch-card{ background:var(--paper-2); border:1px solid var(--rule);"
    " border-left:3px solid var(--tone, var(--blue)); border-radius:4px; padding:10px 14px; }\n"
    "%(s)s .rvp-watch-card.is-star{ border-left-color:var(--accent); background:#FFFCFA; }\n"
    "%(s)s .rvp-watch-top{ display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;"
    " padding-bottom:5px; border-bottom:1px solid var(--rule); margin-bottom:6px; }\n"
    "%(s)s .rvp-watch-no{ font-family:var(--mono); font-size:11.5px; font-weight:700; color:var(--ink-3); }\n"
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
    "  %(s)s .rv-psix-grid, %(s)s .rvp-hang-grid, %(s)s .rvp-post-grid,"
    " %(s)s .rvp-hero-sub, %(s)s .rvp-act-strip{ grid-template-columns:1fr; }\n"
    "  %(s)s .rv-kpi-bar[data-n='5']{ grid-template-columns:repeat(2,minmax(0,1fr)); }\n"
    "  %(s)s .rv-kpi-bar[data-n='5'] .rv-kpi-item{ grid-column:span 1 !important; }\n"
    "  %(s)s .rvp-tiers{ grid-template-columns:repeat(2,minmax(0,1fr)); }\n"
    "  %(s)s .rv-ss-hd, %(s)s .rv-ss-row{ grid-template-columns:124px minmax(0,1fr) 70px 76px; }\n"
    "}\n"
) % {"s": _PAPER_SCOPE}

_PAPER_CSS_CACHE = {"key": None, "css": None}


def _strip_css_comments(text):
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
    out = []
    for prelude, body in _iter_css_rules(css):
        p = _strip_css_comments(prelude).strip()
        if not p or p.startswith("@page"):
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


def _paper_scope_css(owner=None):
    m = owner._md2html() if owner is not None else None
    if m is None:
        return ""
    css_path = getattr(owner, "REPORT_CSS_PATH", "")
    shield = getattr(owner, "_PAPER_SHIELD", _PAPER_SHIELD)
    try:
        st = os.stat(css_path)
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size, hashlib.md5(shield.encode("utf-8")).hexdigest()[:12])
    if _PAPER_CSS_CACHE["key"] == key and _PAPER_CSS_CACHE["css"]:
        return _PAPER_CSS_CACHE["css"]
    try:
        with open(css_path, encoding="utf-8") as f:
            raw = f.read()
    except OSError:
        return ""
    scoped = _scope_css(raw, _PAPER_SCOPE)
    if _css_escaped_scope(scoped, _PAPER_SCOPE):
        return ""
    scoped = scoped + shield
    _PAPER_CSS_CACHE.update(key=key, css=scoped)
    return scoped


def reset_css_cache():
    _PAPER_CSS_CACHE.update(key=None, css=None)


def _inline_svg_paper(html, md_dir, max_bytes=2_000_000):
    if not html:
        return html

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
        return svg if "<svg" in svg else m.group(0)

    return re.sub(r'<img[^>]*src="([^"]+\.svg)"[^>]*>', _repl, html)
