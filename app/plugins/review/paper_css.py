# -*- coding: utf-8 -*-
"""review 纸面模式 CSS 作用域化与 SVG 内联。"""
from __future__ import annotations

import hashlib
import os
import re

_PAPER_SCOPE = "#panel-review .rv-paper"
_CSS_STRIP_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*[\s\S]*?\*/')

_SHIELD_RAW = """
header.masthead, section { display:block }
header.masthead, .brief-notes p, .meta p { margin:0 }
figure.chart svg { display:block; width:100%; height:auto; max-width:100%; min-width:var(--chart-min); margin:0 auto }
.doc { --rv-col:min(100%, 56rem) }
.doc p, .doc li, .doc dd, .doc blockquote, .doc .quote, .doc .takeaway, .doc .alert, .doc .keycard, .doc .warning, .doc .highlight, .doc .bi dd, .doc h1, .doc h2, .doc h3, .doc h4, .doc hr, .doc .sec-h, .doc .table-wrapper, .doc .tbl, .doc figure.chart, .doc .rv-chart, .rvp-hero, .rvp-prose-card, .rv-kpi-bar, .rv-seesaw, .rv-psix, .rvp-ev-card, .rvp-kv-strip, .rvp-ledger, .rvp-fund-wrap, .rvp-news-list, .rvp-watch-list, .rvp-check-list, .rvp-act-strip, .rvp-post-hd, .rvp-post-grid { max-width:var(--rv-col) }
.sec { padding:20px 0 6px }
.sec.sec--major { background:transparent; box-shadow:none; margin:0; padding:22px 0 8px; border-top:2px solid var(--ink) }
.tone-q3 { --tone:#B3322A; --mk-wb:4px; --mk-hb:16px; --mk-r:1px }
.sec-h { margin:0 0 11px }
.s-t { font-size:18px }
.sec--major .s-t { font-size:19px }
h3 { margin:18px 0 8px; font-size:15px }
p { margin:7px 0; line-height:1.72 }
ul, ol { margin:7px 0 8px 2px }
hr { margin:20px 0 }
.mh-band { padding:15px var(--pad-x) 14px }
.mh-title { font-size:22px; margin-top:8px }
.mh-foot { margin-top:6px }
.brief { padding:9px var(--pad-x) 10px }
.sheet { max-width:calc(56rem + var(--pad-x) * 2); margin-left:auto; margin-right:auto }
.brief .bi dd { max-width:none; font-size:11.8px; line-height:1.56; color:var(--ink-3) }
.brief-notes { grid-column:1 / -1; margin-top:2px; padding-top:8px; border-top:1px dotted var(--rule-2); font-size:11.5px; line-height:1.62; color:var(--ink-3) }
.brief-notes p + p, .rvp-ver-body { margin-top:4px }
.meta { font-size:11.8px; line-height:1.6; color:var(--ink-3); margin:10px 0 }
table, .rv-psix-det table { min-width:0; font-size:13px }
thead th, .rv-psix-det table, .rv-psix-empty { font-size:12px }
thead th, tbody td { padding:7px 10px }
tbody td { line-height:1.56 }
table thead th { background:#F2EFE9; color:var(--ink); border-top:2px solid var(--ink); border-bottom:1px solid var(--rule-2); font-weight:600 }
table.rv-tb-merge { min-width:720px; font-size:12.5px }
table.rv-tb-merge .tb-divide { border-left:2px solid var(--rule-2) }
table.rv-tb-merge tr.tb-grp th { text-align:center; font-size:12px; letter-spacing:.06em }
table.rv-tb-merge td { padding:5px 8px; line-height:1.45 }
table.rv-tb-merge th.tb-front { background:#FBEFEC; color:var(--up); border-top:2px solid var(--up) }
table.rv-tb-merge th.tb-back { background:#EAF4EF; color:var(--down); border-top:2px solid var(--down) }
tr.rvp-row-base { background:#FDF8F3 }
tr.rvp-row-base td:first-child { border-left:3px solid var(--accent) }
table.rvp-q3-tbl th:nth-child(1), table.rvp-q3-tbl td:nth-child(1) { text-align:center; width:34px; font-family:var(--mono); font-weight:700 }
table.rvp-q3-tbl th:nth-child(2) { width:24% }
table.rvp-q3-tbl th:nth-child(3) { width:33% }
table.rvp-q3-tbl th:nth-child(4) { width:23% }
table.rvp-q3-tbl th:nth-child(5) { width:17% }
.rvp-q3-ref, .rv-psix-chip { display:inline-flex; align-items:center; gap:4px; white-space:nowrap }
.takeaway { font-size:18px; line-height:1.68; padding:13px 18px; margin:0 0 10px; border-left-width:4px; border-radius:0 5px 5px 0 }
.keycard { font-size:15.5px; line-height:1.68; padding:11px 15px; margin:0 0 10px; border-left-width:4px; border-radius:0 5px 5px 0 }
.alert { font-size:16px; line-height:1.68; padding:11px 15px; margin:0 0 14px; border-left-width:4px; border-radius:0 5px 5px 0 }
.doc > .takeaway:first-child { margin-top:16px }
.rvp-hero { margin:14px 0 8px; gap:10px }
.rvp-hero .takeaway, .rvp-hero .keycard, .rvp-hero .alert { margin:0; max-width:none; box-shadow:0 1px 3px rgba(20,24,29,.04) }
.rvp-hero-sub { display:grid; grid-template-columns:minmax(0,1.32fr) minmax(0,1fr); gap:10px; align-items:stretch }
.rvp-tri-hd { font-size:13.5px; font-weight:700; color:var(--blue); margin-bottom:6px }
.rvp-tri-list > li { padding:5px 0 0; margin:0; border-top:1px dotted #D5DFEA; display:grid; grid-template-columns:24px minmax(0,1fr); gap:6px; align-items:baseline; font-size:13.5px; line-height:1.62; color:var(--ink-2) }
.rvp-tri-list > li::before, .rv-fold-tbl > summary::-webkit-details-marker, .rv-psix-det > summary::-webkit-details-marker { display:none }
.rvp-tri-list > li:first-child, .rvp-prose-list > li:first-child { border-top:none; padding-top:0 }
.rvp-tri-no, .rv-kpi-v, .rv-ss-nm small, .rv-ss-pct, .rv-ss-amp, .rv-psix-no, .rvp-fund-no, .rvp-check-no, .rv-psix-cnt, .rv-psix-chip em, .rvp-hang-id, .rvp-news-no, .rvp-learn-no, .rvp-tier-top b, .rvp-watch-no { font-family:var(--mono) }
.rvp-up, .rvp-dn, .rv-kpi-v, .rv-kpi-s, .rv-ss-nm small, .rv-ss-pct, .rv-ss-amp, .rv-psix-chip em, .rvp-kv-v, .rvp-fund-sum, .rvp-tier-top b { font-variant-numeric:tabular-nums }
.rvp-hero, .rvp-tri-list, .rvp-prose-list, .rv-psix-card, .rvp-ev-card, .rvp-ledger, .rvp-lg-group, .rvp-ver-list, .rvp-learn-list, .rvp-fund-wrap, .rvp-news-list, .rvp-watch-list, .rvp-check-list, .rvp-fund-rows, .rvp-news-tracks { display:flex; flex-direction:column }
.rvp-tri-list, .rvp-prose-list { list-style:none; margin:0; padding:0; gap:5px }
.doc .rv-chart, .rv-kpi-item, .rv-seesaw, .rv-psix-card, .rvp-ev-card, .rvp-kv-cell, .rvp-hang-card, .rvp-ver-card, .rvp-fund-card, .rvp-news-card, .rvp-act-card, .rvp-post-card, .rvp-watch-card, .rvp-check-card { background:var(--paper-2); border:1px solid var(--rule); border-radius:4px }
.rv-kpi-item, .rv-ss-nm, .rv-psix-card, .rvp-ev-v, .rvp-fund-v, .rvp-news-v, .rvp-kv-cell, .rvp-tier-it, .rvp-act-card { min-width:0 }
.rv-psix-card, .rvp-hang-card, .rvp-fund-card, .rvp-news-card { border-left:3px solid var(--blue) }
.rvp-ev-card, .rvp-watch-card { border-left:3px solid var(--tone,var(--blue)) }
.rvp-ver-card { border-left:3px solid var(--ink-4); padding:10px 13px }
.rvp-check-card { border-left:3px solid var(--rule-2); padding:9px 13px }
.rv-psix-card.c-up, .rvp-ver-card.is-miss { border-left-color:var(--up) }
.rv-psix-card.c-dn, .rvp-ver-card.is-hit { border-left-color:var(--down) }
.rv-psix-card.c-warn, .rvp-fund-card.t-margin, .rvp-check-card.is-warn { border-left-color:#B07A1E }
.rv-psix-card.c-blue, .rvp-fund-card.t-etf, .rvp-check-card.is-note { border-left-color:var(--blue) }
.rvp-fund-card.t-flow { border-left-color:var(--accent) }
.rvp-watch-card.is-star, .rvp-check-card.is-err { border-left-color:var(--accent); background:#FFFCFA }
.doc .rv-chart { padding:12px 14px; margin:14px 0 16px }
.rvp-up, .rvp-dn { display:inline; background:transparent; border:none; padding:0; box-shadow:none }
.rvp-up, .rv-psix-chip em.rvp-up, .rvp-fund-sum b.rvp-up { color:var(--up) }
.rvp-dn, .rv-psix-chip em.rvp-dn, .rvp-fund-sum b.rvp-dn { color:var(--down) }
.rvp-pill { display:inline-block; font-size:11.5px; font-weight:600; line-height:1.45; padding:1px 7px; border-radius:3px; white-space:nowrap }
.rvp-pill-red, .rv-ss-pct.u { background:var(--up-bg); color:var(--up) }
.rvp-pill-green, .rv-ss-pct.d { background:var(--down-bg); color:var(--down) }
.rvp-pill-gold, .rv-ss-flag { background:#FBF5E6; color:var(--gold) }
.rvp-pill-gray, .rv-ss-pct.z { background:var(--paper-3); color:var(--ink-3) }
.rvp-prose-card { margin:10px 0 12px; padding:11px 15px; background:var(--paper-2); border:1px solid var(--rule); border-left:3px solid var(--blue); border-radius:0 5px 5px 0 }
.rvp-prose-lead { font-size:14.2px; font-weight:600; line-height:1.68; color:var(--ink); margin:0 0 8px }
.rvp-prose-list > li { margin:0; padding:5px 0 0 14px; border-top:1px dotted var(--rule); position:relative; font-size:13.5px; line-height:1.72; color:var(--ink-2) }
.rvp-prose-list > li::before { content:'·'; position:absolute; left:2px; top:5px; color:var(--blue); font-weight:700 }
.rvp-prose-list > li:first-child::before { top:0 }
.rv-kpi-bar, .rvp-kv-strip, .rvp-hang-grid { display:grid; gap:8px }
.rv-kpi-bar, .rv-seesaw { margin:12px 0 16px }
.rv-kpi-bar { grid-template-columns:repeat(auto-fit,minmax(168px,1fr)) }
.rv-kpi-bar[data-n='5'] { grid-template-columns:repeat(6,minmax(0,1fr)) }
.rv-kpi-bar[data-n='5'] .rv-kpi-item:nth-child(-n+3) { grid-column:span 2 }
.rv-kpi-bar[data-n='5'] .rv-kpi-item:nth-child(n+4) { grid-column:span 3 }
.rv-kpi-item { border-top:2px solid var(--rule-2); padding:10px 12px }
.rv-kpi-item[data-tone='bull'] { border-top-color:var(--up) }
.rv-kpi-item[data-tone='bear'] { border-top-color:var(--down) }
.rv-kpi-grp { white-space:nowrap; display:inline-block }
.brief .bi dt, .rv-kpi-k, .rvp-kv-k, .rv-ss-hd, .rv-psix-no, .rvp-fund-no, .rvp-check-no, .rv-psix-rule, .rv-ss-nm small, .rv-psix-cnt { font-size:11px; color:var(--ink-3) }
.rv-kpi-k, .rvp-kv-k { letter-spacing:.03em; line-height:1.35 }
.rv-kpi-v { font-size:14.5px; font-weight:700; color:var(--ink); margin-top:3px; line-height:1.35 }
.rv-kpi-v .rv-kpi-tag { font-size:11.5px; font-weight:600; margin-left:3px }
.rv-kpi-s { font-size:11.5px; color:var(--ink-3); margin-top:4px; line-height:1.45 }
.rv-kpi-s strong { font-weight:600; color:var(--ink-2) }
.rv-seesaw { border-color:var(--rule-2); padding:11px 14px 10px }
.rv-ss-hd, .rv-ss-row { display:grid; grid-template-columns:218px minmax(0,1fr) 78px 104px; gap:10px }
.rv-ss-hd { padding-bottom:6px; border-bottom:1px solid var(--rule) }
.rv-ss-hd span:nth-child(2) { text-align:center }
.rv-ss-hd span:nth-child(3), .rv-ss-hd span:nth-child(4) { text-align:right }
.rv-ss-row { align-items:center; padding:6px 0; border-bottom:1px dashed #ECE7DE }
.rv-ss-row:last-of-type { border-bottom:none }
.rv-ss-nm { display:flex; align-items:baseline; justify-content:space-between; gap:5px }
.rv-ss-nm b { font-size:13px; font-weight:600; color:var(--ink); white-space:nowrap }
.rv-ss-nm small, .rvp-ev-lb, .rvp-fund-lb, .rvp-news-lb { white-space:nowrap }
.rv-ss-nm small i { font-style:normal; color:var(--ink-4); margin:0 2px }
.rv-ss-flag { display:inline-block; font-size:10.5px; padding:0 5px; border-radius:2px; margin-left:4px; font-weight:600 }
.rv-ss-track, .rvp-tier-tr { position:relative; border-radius:2px }
.rv-ss-track { height:14px; background:var(--paper-3) }
.rvp-tier-tr { height:7px; background:#EAE5DC }
.rv-ss-track::before, .rvp-tier-tr::before { content:''; position:absolute; left:50%; top:0; bottom:0; width:1px; background:var(--ink-4) }
.rv-ss-bar, .rvp-tier-bar { position:absolute; top:2px; bottom:2px; border-radius:2px }
.rvp-tier-bar { top:0; bottom:0 }
.rv-ss-bar.p, .rvp-tier-bar.p { left:50%; background:var(--up) }
.rv-ss-bar.n, .rvp-tier-bar.n { right:50%; background:var(--down) }
.rv-ss-pct { font-size:12.5px; font-weight:700; text-align:right; padding:1px 6px; border-radius:2px }
.rv-ss-amp { display:flex; align-items:center; justify-content:flex-end; gap:6px; font-size:11.5px; color:var(--ink-3) }
.rv-ss-amp i { display:inline-block; height:6px; background:var(--rule-2); border-radius:1px }
.rv-fold-tbl { margin-top:8px; padding-top:7px; border-top:1px solid var(--rule) }
.rv-fold-tbl > summary, .rv-psix-det > summary { cursor:pointer; font-size:11.5px; color:var(--blue); list-style:none; user-select:none }
.rv-fold-tbl > summary::before, .rv-psix-det > summary::before { content:'\25B8 ' }
.rv-fold-tbl[open] > summary::before, .rv-psix-det[open] > summary::before { content:'\25BE ' }
.rv-fold-tbl .table-wrapper { margin:8px 0 2px }
.rv-psix, .rvp-act-strip { margin:10px 0 16px }
.rv-psix-grid, .rvp-post-grid { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; align-items:stretch }
.rv-psix-card, .rvp-post-card { padding:10px 12px }
.rv-psix-card, .rvp-prose-list, .rvp-fund-rows, .rvp-news-tracks { gap:6px }
.rv-psix-top, .rvp-ver-top, .rvp-fund-hd, .rvp-news-top, .rvp-watch-top, .rvp-check-hd { display:flex; align-items:baseline; gap:8px; flex-wrap:wrap }
.rv-psix-top, .rvp-check-hd { gap:7px }
.rv-psix-top b, .rvp-ver-top, .rvp-check-hd { font-size:13.5px; font-weight:700; color:var(--ink) }
.rv-psix-cnt { margin-left:auto; padding:1px 7px; border-radius:2px; background:var(--paper-3); color:var(--ink-2) }
.rv-psix-chips { display:flex; flex-wrap:wrap; gap:5px }
.rv-psix-chip { font-size:12px; padding:2px 7px; border-radius:3px; background:var(--paper); border:1px solid var(--rule); color:var(--ink) }
.rv-psix-chip em { font-style:normal; font-size:11.5px; color:var(--ink-3) }
.rv-psix-chip .st { font-size:10.5px; padding:0 4px; border-radius:2px; background:#EFECE5; color:var(--ink-3) }
.rv-psix-empty { color:var(--ink-3); padding:2px 0 }
.rv-psix-hhi { display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding-top:2px }
.rv-psix-hhi svg { flex:none; display:block }
.rv-psix-hhi-meta { font-size:11.5px; color:var(--ink-3); line-height:1.55; min-width:150px; flex:1 }
.rv-psix-hhi-meta b, .rvp-ev-row.is-act .rvp-ev-v, .rvp-news-tr.is-verify .rvp-news-v, .rvp-fund-row.is-read .rvp-fund-v { color:var(--ink) }
.rv-psix-tier { display:flex; height:8px; border-radius:2px; overflow:hidden; gap:1px; margin-top:4px; background:#EFECE5 }
.rv-psix-rule { border-top:1px dotted var(--rule); padding-top:5px; margin-top:auto; line-height:1.55 }
.rv-psix-det { margin-top:1px }
.rv-psix-det .table-wrapper { margin:6px 0 0; border-color:var(--rule) }
.rv-psix-det thead th { font-size:11px; padding:5px 7px; letter-spacing:.03em }
.rv-psix-det tbody td { padding:4px 7px; line-height:1.45 }
.rvp-ev-card { padding:9px 13px; margin:6px 0 12px; gap:5px }
.rvp-ev-row, .rvp-news-tr { display:grid; grid-template-columns:64px minmax(0,1fr); gap:8px; align-items:baseline; font-size:13px; line-height:1.62 }
.rvp-news-tr { font-size:13.5px; line-height:1.68 }
.rvp-ev-lb, .rvp-fund-lb, .rvp-news-lb { font-size:11.5px; font-weight:600; color:var(--ink-3) }
.rvp-ev-v, .rvp-fund-v, .rvp-news-v { color:var(--ink-2) }
.rvp-ev-row.is-tags .rvp-ev-v { color:var(--ink); font-weight:600 }
.rvp-ev-row.is-act, .rvp-news-tr.is-verify { border-top:1px dotted var(--rule); padding-top:5px; margin-top:1px }
.rvp-ev-row.is-act .rvp-ev-lb, .rvp-news-tr.is-verify .rvp-news-lb, .rvp-act-card.t-do .rvp-act-hd, .rvp-check-grp-hd.is-err, .rvp-watch-card.is-star .rvp-watch-no { color:var(--accent) }
.rvp-kv-strip { grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); margin:10px 0 14px }
.rvp-kv-cell, .rvp-hang-card { padding:8px 11px }
.rvp-kv-v { font-size:13px; font-weight:600; color:var(--ink); margin-top:2px; line-height:1.5 }
.rvp-ledger { margin:14px 0 18px; gap:14px }
.rvp-ledger + .rvp-ledger { margin-top:-4px }
.rvp-lg-group, .rvp-ver-list, .rvp-learn-list, .rvp-check-list { gap:8px }
.rvp-lg-hd { display:flex; align-items:center; gap:8px; font-size:13.5px; font-weight:700; color:var(--ink); padding-bottom:4px; border-bottom:1px solid var(--rule) }
.rvp-lg-hd small { font-size:12px; font-weight:500; color:var(--ink-3) }
.rvp-hang-grid { grid-template-columns:repeat(auto-fit,minmax(240px,1fr)) }
.rvp-hang-card, .rvp-act-bd, .rvp-post-v, .rvp-check-body { font-size:13px; line-height:1.65; color:var(--ink-2) }
.rvp-hang-id, .rvp-news-no { display:inline-block; font-size:11.5px; font-weight:700; color:var(--blue); background:#EEF2F7; padding:0 6px; border-radius:3px }
.rvp-hang-id { margin-right:6px }
.rvp-ver-top { line-height:1.5 }
.rvp-ver-body, .rvp-learn-b, .rvp-fund-plain, .rvp-watch-body { font-size:13.5px; line-height:1.7; color:var(--ink-2) }
.rvp-learn-b { margin-top:3px }
.rvp-learn-card { display:grid; grid-template-columns:30px minmax(0,1fr); gap:10px; align-items:start; background:#FBF8F1; border:1px solid var(--rule); border-radius:4px; padding:10px 13px }
.rvp-learn-no { font-size:13px; font-weight:700; color:var(--gold); padding-top:2px }
.rvp-learn-t, .rvp-fund-hd b, .rvp-watch-title, .rvp-news-title { font-size:14px; font-weight:700; color:var(--ink); line-height:1.5 }
.rvp-news-title { flex:1; min-width:200px }
.rvp-fund-wrap, .rvp-news-list, .rvp-watch-list, .rvp-check-list { gap:10px; margin:10px 0 14px }
.rvp-watch-list, .rvp-post-grid { gap:9px }
.rvp-fund-card, .rvp-news-card { padding:11px 14px }
.rvp-fund-hd, .rvp-news-top, .rvp-watch-top { padding-bottom:6px; border-bottom:1px solid var(--rule); margin-bottom:7px }
.rvp-fund-sum { font-size:13px; color:var(--ink-2); margin-left:auto }
.rvp-fund-row { display:grid; grid-template-columns:92px minmax(0,1fr); gap:8px; font-size:13.5px; line-height:1.68; align-items:baseline }
.rvp-fund-row.is-read { border-top:1px dotted var(--rule); padding-top:6px; margin-top:2px }
.rvp-fund-row.is-read .rvp-fund-lb, .rvp-post-k, .rvp-post-hd, .rvp-tri-no { color:var(--blue) }
.rvp-tiers { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; margin:6px 0 8px; padding:8px 10px; background:var(--paper); border:1px solid var(--rule); border-radius:4px }
.rvp-tier-top { display:flex; justify-content:space-between; align-items:baseline; font-size:11.5px; margin-bottom:4px }
.rvp-tier-top span { color:var(--ink-3) }
.rvp-tier-top b { font-size:12.5px }
.rvp-act-strip { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:9px }
.rvp-act-card { border-top:3px solid var(--blue); padding:9px 12px }
.rvp-act-card.t-do { border-top-color:var(--accent) }
.rvp-act-card.t-no { border-top-color:var(--ink-3) }
.rvp-act-card.t-check { border-top-color:var(--gold) }
.rvp-act-hd, .rvp-post-k, .rvp-check-hd { margin-bottom:4px }
.rvp-act-hd, .rvp-post-k { font-size:12px; font-weight:700; color:var(--ink) }
.rvp-act-card.t-check .rvp-act-hd, .rvp-check-grp-hd.is-warn { color:var(--gold) }
.rvp-post-hd { font-size:13px; font-weight:700; margin:12px 0 6px }
.rvp-check-grp-hd { font-size:12.5px; font-weight:700; color:var(--ink); margin:4px 0 0; padding:2px 0; border-bottom:1px solid var(--rule) }
.rvp-post-grid { margin:8px 0 14px }
.rvp-watch-card { padding:10px 14px }
.rvp-watch-no { font-size:11.5px; font-weight:700; color:var(--ink-3) }
.rvp-tri-no { font-size:11px; font-weight:700 }
@media (max-width:760px){
  .rv-psix-grid, .rvp-hang-grid, .rvp-post-grid, .rvp-hero-sub, .rvp-act-strip { grid-template-columns:1fr }
  .rv-kpi-bar[data-n='5'], .rvp-tiers { grid-template-columns:repeat(2,minmax(0,1fr)) }
  .rv-kpi-bar[data-n='5'] .rv-kpi-item { grid-column:span 1 !important }
  .rv-ss-hd, .rv-ss-row { grid-template-columns:124px minmax(0,1fr) 70px 76px }
}
"""

_PAPER_CSS_CACHE = {"key": None, "css": None}
_strip_css_comments = lambda text: _CSS_STRIP_RE.sub(lambda m: "" if m.group(0).startswith("/*") else m.group(0), text)


def _skip_quoted(text, i):
    q, n, j = text[i], len(text), i + 1
    while j < n and text[j] != q:
        j += 2 if text[j] == "\\" else 1
    return j + 1


def _iter_css_rules(css):
    clean, blocks, i, seg = _strip_css_comments(css), [], 0, 0
    n = len(clean)
    while i < n:
        c = clean[i]
        if c in "\"'":
            i = _skip_quoted(clean, i)
        elif c == "{":
            prelude, depth, j = clean[seg:i], 1, i + 1
            while j < n and depth:
                j = _skip_quoted(clean, j) if clean[j] in "\"'" else j + 1
                if j <= n and clean[j - 1] in "{}":
                    depth += 1 if clean[j - 1] == "{" else -1
            blocks.append((prelude, clean[i + 1:j - 1]))
            i = seg = j
        else:
            if c == "}":
                seg = i + 1
            i += 1
    return blocks


def _split_selectors(sel_text):
    parts, depth, buf = [], 0, []
    for ch in sel_text:
        depth += 1 if ch in "([" else (-1 if ch in ")]" else 0)
        if ch == "," and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    return [p.strip() for p in parts + ["".join(buf)] if p.strip()]


def _scope_selectors(sel_text, scope):
    return ", ".join(scope if s in (":root", "html", "body") else (f"{scope} *" if s == "*" else f"{scope} {s}")
                     for s in _split_selectors(sel_text))


def _scope_css(css, scope):
    out = []
    for prelude, body in _iter_css_rules(css):
        p = prelude.strip()
        if p.startswith("@media") and "print" not in p.lower():
            out.append(f"{p}{{{_scope_css(body, scope)}}}")
        elif p and not p.startswith("@"):
            out.append(f"{_scope_selectors(p, scope)}{{{body}}}")
    return "\n".join(out)


def _css_escaped_scope(css, scope):
    for prelude, body in _iter_css_rules(css):
        p = prelude.strip()
        if p.startswith("@media") and (bad := _css_escaped_scope(body, scope)):
            return bad
        if p and not p.startswith("@") and (bad := next((s[:120] for s in _split_selectors(p) if not s.startswith(scope)), None)):
            return bad
    return None


_PAPER_SHIELD = "\n" + _scope_css(_SHIELD_RAW, _PAPER_SCOPE) + "\n"


def _paper_scope_css(owner=None):
    if owner is None or owner._md2html() is None:
        return ""
    css_path, shield = getattr(owner, "REPORT_CSS_PATH", ""), getattr(owner, "_PAPER_SHIELD", _PAPER_SHIELD)
    try:
        st = os.stat(css_path)
    except OSError:
        return ""
    key = (st.st_mtime_ns, st.st_size, hashlib.md5(shield.encode("utf-8")).hexdigest()[:12])
    if _PAPER_CSS_CACHE["key"] == key and _PAPER_CSS_CACHE["css"]:
        return _PAPER_CSS_CACHE["css"]
    try:
        with open(css_path, encoding="utf-8") as f:
            scoped = _scope_css(f.read(), _PAPER_SCOPE)
    except OSError:
        return ""
    if _css_escaped_scope(scoped, _PAPER_SCOPE):
        return ""
    _PAPER_CSS_CACHE.update(key=key, css=scoped + shield)
    return _PAPER_CSS_CACHE["css"]


reset_css_cache = lambda: _PAPER_CSS_CACHE.update(key=None, css=None)


def _inline_svg_paper(html, md_dir, max_bytes=2_000_000):
    if not html:
        return html
    from app.plugins.review.render import _safe_svg_path, _sanitize_html
    def _repl(m):
        if not (p := _safe_svg_path(md_dir, m.group(1))):
            return m.group(0)
        try:
            if not os.path.exists(p) or os.path.getsize(p) > max_bytes:
                return m.group(0)
            with open(p, encoding="utf-8") as f:
                svg = f.read()
        except OSError:
            return m.group(0)
        return _sanitize_html(svg) if "<svg" in svg else m.group(0)
    return re.sub(r'<img[^>]*src="([^"]+\.svg)"[^>]*>', _repl, html)
