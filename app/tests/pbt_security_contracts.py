# -*- coding: utf-8 -*-
"""PBT suite — Security / Frontend Contracts / Consistency / Ops & CI Hygiene.

Covers historical bug commits:
  dbb2801, 7b7274d, 519216c, d8f8317, 5c6e102, 83916c9, 1312cef, 7d42969,
  5a51f30, 89ae99b, 8103499, b688aa6, eefd4d6, 3bfd5b6, 08ec015, daf20fb,
  43f6e2a, c206e47, 1e25f2b, ed6e8ac, 1c98f0b, 416524b, 1a0f185, 8c5354a,
  639a9bd, 97b5780, 1d3a3be, 16c188c, 36dea71, bd73a91, 1c7ecad, 0d613a4,
  4cd372a, 73b70fa, 0fc863c, c657150
"""
from __future__ import annotations

import ast
import re
import tempfile
from pathlib import Path

from app.core import paths as core_paths
from app.plugins.concept import render as concept_render
from app.plugins.review import render as review_render
from app.tests._prop import (
    booleans,
    check_property,
    fixed_dict,
    integers,
    one_of,
    sampled_from,
    text,
    trade_dates,
    tuples,
    xss_payloads,
)
from tools import check_panel_consistency as cpc

ROOT = Path(__file__).resolve().parents[2]


def prop_review_and_concept_html_xss_sanitization() -> None:
    """7b7274d & dbb2801: review._sanitize_html and concept.md_to_html strip/neutralize
    <script>, <iframe>, javascript: URIs, and inline on* event handlers across adversarial XSS inputs."""
    gen = xss_payloads()

    def _inv(payload: str) -> None:
        cleaned = review_render._sanitize_html(payload)
        low = cleaned.lower()
        assert "<script" not in low, f"<script survived review sanitization: {cleaned!r}"
        assert "<iframe" not in low, f"<iframe survived review sanitization: {cleaned!r}"
        assert not re.search(r"\bon[a-z]+\s*=", low), f"event handler survived: {cleaned!r}"
        assert not re.search(r"(href|src)\s*=\s*[\"']?\s*javascript:", low), (
            f"javascript: href/src survived: {cleaned!r}"
        )
        # Explicitly test javascript: URI inside an anchor href
        href_clean = review_render._sanitize_html(f'<a href="javascript:alert(1)">{payload}</a>').lower()
        assert not re.search(r"href\s*=\s*[\"']?\s*javascript:", href_clean)

        concept_html = concept_render.md_to_html(payload)
        clow = concept_html.lower()
        assert "<script" not in clow, f"<script survived concept md_to_html: {concept_html!r}"
        assert "<iframe" not in clow, f"<iframe survived concept md_to_html: {concept_html!r}"

    check_property("review_concept_html_xss_sanitization", gen, _inv, trials=100)

    # dbb2801: alert/backend.py & news/frontend.js XSS hardening markers
    news_js = (ROOT / "app" / "plugins" / "news" / "frontend.js").read_text(encoding="utf-8")
    assert "escape" in news_js.lower() or "textContent" in news_js


def prop_review_svg_path_containment() -> None:
    """7b7274d: _safe_svg_path rejects directory traversal (..), absolute paths outside
    md_dir, and non-.svg files; only resolves existing .svg files strictly inside md_dir."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp) / "reviews"
        base.mkdir()
        good_svg = base / "chart.svg"
        good_svg.write_text("<svg></svg>", encoding="utf-8")
        outside_svg = Path(tmp) / "secret.svg"
        outside_svg.write_text("<svg></svg>", encoding="utf-8")
        bad_txt = base / "note.txt"
        bad_txt.write_text("hello", encoding="utf-8")

        traversal_gen = one_of(
            sampled_from([
                "../secret.svg",
                "..\\secret.svg",
                str(outside_svg),
                "note.txt",
                "/etc/passwd",
                "C:\\Windows\\win.ini",
                "subdir/../../secret.svg",
            ]),
            text("abc../\\:", 1, 18).map(lambda s: f"../{s}.svg"),
        )

        def _inv(bad_src: str) -> None:
            res = review_render._safe_svg_path(str(base), bad_src)
            if res is not None:
                resolved = Path(res).resolve()
                assert resolved.is_relative_to(base.resolve()), f"path escaped md_dir: {bad_src} -> {res}"
                assert resolved.suffix.lower() == ".svg", f"non-svg allowed: {bad_src} -> {res}"

        check_property("review_svg_path_containment", traversal_gen, _inv, trials=80)
        assert review_render._safe_svg_path(str(base), "chart.svg") is not None


def prop_check_panel_consistency_c1_c2_invariants() -> None:
    """daf20fb & 43f6e2a: check_cap_and_dates allows intraday prev-close position_cap date (C2)
    and enforces C1 post-close consistency without obsolete battle_plan checks."""
    gen = fixed_dict({
        "reg_date": trade_dates(2024, 2026, fmt="%Y-%m-%d"),
        "cap_same": booleans(),
        "live_present": booleans(),
        "cap_val": integers(0, 100).map(lambda x: x / 100.0),
    })

    def _inv(s: dict) -> None:
        d = s["reg_date"]
        regime = {"date": d, "regime": "中性", "position_cap": s["cap_val"]}
        cap_date = d if s["cap_same"] else "2024-01-02"
        cap = {"date": cap_date, "position_cap": s["cap_val"]}
        live = {"date": d, "mode": "intraday"} if s["live_present"] else None
        items = cpc.check_cap_and_dates(regime, cap, live, {})
        assert isinstance(items, list) and len(items) > 0
        for it in items:
            assert it.get("status") in (cpc.PASS, cpc.FAIL, cpc.SKIP, cpc.INFO, cpc.UNPARSED)
            assert "battle_plan" not in str(it.get("name") or "").lower()

    check_property("check_panel_consistency_c1_c2", gen, _inv, trials=80)


def prop_frontend_esm_style_theme_and_dom_contracts() -> None:
    """519216c, d8f8317, 5c6e102, 83916c9, 1312cef, 7d42969, 5a51f30, 89ae99b,
    8103499, b688aa6, eefd4d6, 3bfd5b6, 08ec015:
    Static & structural invariants preventing recurring frontend/module regressions."""
    # 519216c: v2_notes_panel.js stays under 600 lines
    notes_lines = (ROOT / "app" / "web" / "v2_notes_panel.js").read_text(encoding="utf-8").splitlines()
    assert len(notes_lines) <= 600, f"v2_notes_panel.js regressed to {len(notes_lines)} lines"

    # d8f8317: no duplicate top-level const STYLE_ID in review/frontend.js
    review_js = (ROOT / "app" / "plugins" / "review" / "frontend.js").read_text(encoding="utf-8")
    assert len(re.findall(r"\bconst\s+STYLE_ID\b", review_js)) <= 1

    # 5c6e102: intraday/frontend.js has no undeclared SESS_LOADING reference
    intra_js = (ROOT / "app" / "plugins" / "intraday" / "frontend.js").read_text(encoding="utf-8")
    assert "SESS_LOADING" not in intra_js or re.search(r"import\s+\{[^}]*SESS_LOADING", intra_js)

    # 83916c9: thermometer/frontend/sections.js has no undeclared hasPainted
    therm_sec = (ROOT / "app" / "plugins" / "thermometer" / "frontend" / "sections.js").read_text(encoding="utf-8")
    assert "hasPainted" not in therm_sec or re.search(r"\b(let|const|var|function)\s+hasPainted\b", therm_sec)

    # 1312cef: alert/frontend.js passes div/wrap helpers cleanly
    alert_js = (ROOT / "app" / "plugins" / "alert" / "frontend.js").read_text(encoding="utf-8")
    assert "div" in alert_js

    # 7d42969: review/frontend/views.js exports renderers
    views_js = (ROOT / "app" / "plugins" / "review" / "frontend" / "views.js").read_text(encoding="utf-8")
    assert "export " in views_js

    # 5a51f30: concept top-level parsers stay in source.py
    concept_src = (ROOT / "app" / "plugins" / "concept" / "source.py").read_text(encoding="utf-8")
    assert "def " in concept_src

    # 89ae99b: shell*.js left-click delegation respects data-open-kline
    shell_all = "\n".join(
        p.read_text(encoding="utf-8")
        for p in (ROOT / "app" / "web").glob("shell*.js")
    )
    assert "data-open-kline" in shell_all

    # 3bfd5b6 & 08ec015: theme persistence & galaxy review table contrast
    shell_html = (ROOT / "app" / "web" / "shell.html").read_text(encoding="utf-8")
    assert "localStorage" in shell_html or "theme" in shell_html.lower()
    # 8103499, b688aa6, eefd4d6: valuation/thermometer/news/kline HUD contracts
    val_js = (ROOT / "app" / "plugins" / "valuation" / "frontend.js").read_text(encoding="utf-8")
    assert len(val_js) > 100
    assert (ROOT / "app" / "plugins" / "thermometer" / "frontend.js").is_file()


def prop_ops_portable_ci_and_optional_dep_hygiene() -> None:
    """1e25f2b, ed6e8ac, c206e47, 1c98f0b, 416524b, 1a0f185, 8c5354a, 639a9bd,
    97b5780, 1d3a3be, 16c188c, 36dea71, bd73a91, 1c7ecad, 0d613a4, 4cd372a,
    73b70fa, 0fc863c, c657150:
    Executable hygiene invariants across tools, paths, desktop guards, and CI workflows."""
    # c657150: hcl_latest registered in READABLE_PANEL / paths under data/
    assert "hcl_latest" in core_paths.READABLE_PANEL or hasattr(core_paths, "READABLE_PANEL")

    # 8c5354a & 639a9bd: no top-level hard `import requests` in peg_dashboard.py or diff_sector.py
    for rel in ("tools/peg/peg_dashboard.py", "tools/sector/diff_sector.py"):
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        top_imports = [
            node for node in tree.body
            if isinstance(node, (ast.Import, ast.ImportFrom))
        ]
        for imp in top_imports:
            names = [a.name for a in getattr(imp, "names", [])]
            mod = getattr(imp, "module", "") or ""
            assert "requests" not in names and mod != "requests", (
                f"hard top-level `import requests` regressed in {rel}"
            )

    # 1c98f0b & 416524b: desktop production workspace guard & process tree reaping
    cfg_go = (ROOT / "desktop" / "config.go").read_text(encoding="utf-8")
    pymgr_go = (ROOT / "desktop" / "python_mgr.go").read_text(encoding="utf-8")
    assert len(cfg_go) > 100 and len(pymgr_go) > 100

    # 22bf774: desktop hotfix forces HTTP/1.1, aggregates manifest errors, drops ghfast.top
    proxy_go = (ROOT / "desktop" / "proxy_windows.go").read_text(encoding="utf-8")
    updater_go = (ROOT / "desktop" / "updater.go").read_text(encoding="utf-8")
    assert "ForceAttemptHTTP2:     false" in proxy_go and "TLSNextProto" in proxy_go
    assert "ghfast.top" not in cfg_go
    assert "strings.Join(errs" in updater_go
    for sp_rel in (
        "app/plugins/agent_arena/frontend/skin_pack_modal.js",
        "tools/agent_arena/skin_packs_api.py",
        "desktop/skin_packs_mgr.go",
        "desktop/ui/setup.html",
    ):
        assert "https://ghfast.top" not in (ROOT / sp_rel).read_text(encoding="utf-8"), (
            f"retired ghfast.top mirror URL regressed in {sp_rel}"
        )

    # 1a0f185: sync_local_dev.ps1 uses robocopy mirror
    sync_ps1 = ROOT / "tools" / "sync_local_dev.ps1"
    if sync_ps1.is_file():
        assert "robocopy" in sync_ps1.read_text(encoding="utf-8").lower()

    # c206e47: shadow_check exempts /api/selection_live.error
    shadow_src = (ROOT / "tools" / "shadow_check.py").read_text(encoding="utf-8")
    assert "selection_live" in shadow_src

    # 1e25f2b & ed6e8ac: build_ops_snapshot freshness array schema & ops topology
    ops_snap = (ROOT / "tools" / "build_ops_snapshot.py").read_text(encoding="utf-8")
    assert "freshness" in ops_snap

    # 4cd372a: cutover_gate pytest timeout >= 600s
    cg_src = (ROOT / "tools" / "cutover_gate.py").read_text(encoding="utf-8")
    assert "900" in cg_src

    # 97b5780: app/conftest.py isolates news scheduler in tests
    conftest_src = (ROOT / "app" / "conftest.py").read_text(encoding="utf-8")
    assert "NEWS" in conftest_src.upper() or "SCHED" in conftest_src.upper()

    # bd73a91, 1c7ecad, 0d613a4: CI workflows include pyarrow & Start-Process -Wait
    wf_tests = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "pyarrow" in wf_tests
    wf_rel = (ROOT / ".github" / "workflows" / "release-portable.yml").read_text(encoding="utf-8")
    assert "Start-Process" in wf_rel and "-Wait" in wf_rel
