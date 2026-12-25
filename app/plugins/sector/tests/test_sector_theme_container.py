# -*- coding: utf-8 -*-
"""sector × concept 字阶接通、主题守门零违规与安全容器查询契约单测。"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.theme_guard import load_official_tokens, scan_plugin_dir

SECTOR_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SECTOR_DIR.parents[2]
CONCEPT_DIR = PROJECT_ROOT / "app" / "plugins" / "concept"


def test_concept_and_sector_zero_theme_guard_violations() -> None:
    official = load_official_tokens(PROJECT_ROOT)
    concept_hits = scan_plugin_dir(CONCEPT_DIR, PROJECT_ROOT, official)
    sector_hits = scan_plugin_dir(SECTOR_DIR, PROJECT_ROOT, official)
    assert not concept_hits, f"concept 存在主题规范违规: {sorted(concept_hits)}"
    assert not sector_hits, f"sector 存在主题规范违规: {sorted(sector_hits)}"


def test_sector_container_query_isolated_to_sec_stage_and_rem_scale() -> None:
    fe_dir = SECTOR_DIR / "frontend"
    for fname in ("legacy.css.js", "mainline_v3.js", "mainline_view.js"):
        src = (fe_dir / fname).read_text(encoding="utf-8")
        assert len(src.splitlines()) <= 600, f"{fname} 超过 600 行上限"
        assert not re.search(r"font-size\s*:\s*[0-9.]+px", src, re.I), f"{fname} 残留 px 字号"
        for m in re.finditer(r"font-size\s*:\s*([0-9.]+)rem", src, re.I):
            assert float(m.group(1)) >= 0.6875, f"{fname} 字号低于 0.6875rem: {m.group(0)}"

    legacy_src = (fe_dir / "legacy.css.js").read_text(encoding="utf-8")
    ct_selectors = [
        m.group(1).strip()
        for m in re.finditer(r"([^{}\n]+)\{[^{}]*container-type\s*:\s*inline-size[^{}]*\}", legacy_src)
    ]
    assert ct_selectors == [".sector-card .sec-stage"], f"container-type 选择器越界: {ct_selectors}"
    assert "--shadow-1" not in legacy_src
    assert "backdrop-filter:var(--pop-blur)" in legacy_src
    assert "color-mix(in srgb,var(--bg) 64%,transparent)" in legacy_src
