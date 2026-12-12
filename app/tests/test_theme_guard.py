# -*- coding: utf-8 -*-
"""主题规范静态守门（T1–T8）与存量棘轮测试。

守门目标：
1. 新建插件与已对齐示范页（`daxiao`、`valuation`、`news`）零豁免；
2. 存量旧插件的旧债冻结在 `tools/theme_guard_baseline.json`（只许删减、禁增新项）；
3. 8 条规则（T1–T8）均具备正反合成单测防漏网。
"""
from __future__ import annotations

import json
from pathlib import Path

from app.core.theme_guard import (
    KNOWN_RULES,
    LEGACY_PLUGIN_IDS,
    ZERO_EXEMPTION_PLUGINS,
    load_official_tokens,
    plugin_id_from_rel_path,
    scan_all_plugins,
    scan_frontend_source,
)

ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = ROOT / "tools" / "theme_guard_baseline.json"


def _load_baseline(path: Path = BASELINE_PATH) -> tuple[dict, set[tuple[str, str, str]]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    entries = {
        (str(item[0]), str(item[1]), str(item[2]))
        for item in doc.get("entries", [])
    }
    return doc, entries


def test_theme_guard_baseline_schema_and_zero_exemption() -> None:
    """棘轮基线格式校验：有序去重、合法规则 ID、零豁免插件与非存量插件不得入表。"""
    doc = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    assert doc.get("version") == 1
    raw_entries = doc.get("entries")
    assert isinstance(raw_entries, list)

    tuples: list[tuple[str, str, str]] = []
    for item in raw_entries:
        assert isinstance(item, list) and len(item) == 3, f"非法棘轮条目: {item!r}"
        rel, rule_id, sym = item
        assert all(isinstance(x, str) and x for x in (rel, rule_id, sym)), f"空字段: {item!r}"
        assert rule_id in KNOWN_RULES, f"未知规则 ID: {rule_id}"
        assert not rel.split(":")[-1].isdigit(), f"禁止在路径中使用行号: {item!r}"
        pid = plugin_id_from_rel_path(rel)
        assert pid not in ZERO_EXEMPTION_PLUGINS, f"零豁免插件不得出现在基线中: {item!r}"
        assert pid in LEGACY_PLUGIN_IDS, f"非存量旧插件不得出现在基线中: {item!r}"
        tuples.append((rel, rule_id, sym))

    assert len(tuples) == len(set(tuples)), "主题棘轮基线存在重复条目"
    assert tuples == sorted(tuples), "主题棘轮基线必须按字典序排列"


def test_theme_guard_ratchet_no_new_violations() -> None:
    """核心双向棘轮断言：不得新增主题违规；旧债一旦清理须同步从基线删除以收紧棘轮。"""
    _, baseline = _load_baseline()
    actual = scan_all_plugins(ROOT)

    added = sorted(actual - baseline)
    removed = sorted(baseline - actual)
    assert not added, (
        "发现新增主题规范违规（禁止新增！请改用语义 CSS token 与规范动效）：\n"
        + "\n".join(f"  + {item}" for item in added)
    )
    assert not removed, (
        "以下存量主题旧债已清理，请运行 `python -m app.core.theme_guard --write-baseline` 收紧棘轮：\n"
        + "\n".join(f"  - {item}" for item in removed)
    )


def test_zero_exemption_plugins_have_no_violations() -> None:
    """daxiao / valuation / news 及任何未来新插件必须 100% 零违规。"""
    actual = scan_all_plugins(ROOT)
    bad = [
        item for item in sorted(actual)
        if plugin_id_from_rel_path(item[0]) not in LEGACY_PLUGIN_IDS
    ]
    assert not bad, (
        "零豁免插件存在主题规范违规：\n"
        + "\n".join(f"  ! {item}" for item in bad)
    )


# ---------------------------------------------------------------- 规则正反单测（T1–T8）


def _scan(code: str, *, rel_path: str = "app/plugins/demo/frontend.js", plugin_id: str = "demo") -> set[tuple[str, str]]:
    official = load_official_tokens(ROOT)
    hits = scan_frontend_source(code, rel_path, plugin_id, official_tokens=official)
    return {(rule, sym) for _, rule, sym in hits}


def test_t1_raw_hex() -> None:
    assert ("T1_RAW_HEX", "#ff0000") in _scan("const css = '.a{color:#FF0000}';")
    assert ("T1_RAW_HEX", "#fff") in _scan("const css = '.a{background:#fff}';")
    assert _scan("const css = '.a{color:var(--fg)}'; // #ff0000 in comment") == set()


def test_t2_raw_rgba() -> None:
    assert ("T2_RAW_RGBA", "rgba(...)") in _scan("const css = '.a{background:rgba(0,0,0,0.5)}';")
    assert ("T2_RAW_RGBA", "hsl(...)") in _scan("const css = '.a{color:hsl(120, 50%, 50%)}';")
    assert _scan("const css = '.a{background:color-mix(in srgb,var(--bg) 50%,transparent)}';") == set()


def test_t3_custom_scrollbar() -> None:
    assert ("T3_CUSTOM_SCROLLBAR", "::-webkit-scrollbar") in _scan(
        "const css = '.x::-webkit-scrollbar{width:4px}';"
    )
    # 特例：valuation/frontend/skin.js 使用 --sb-* 透传到同源 iframe
    assert _scan(
        "const css = '::-webkit-scrollbar{width:var(--sb-size,7px)}';",
        rel_path="app/plugins/valuation/frontend/skin.js",
        plugin_id="valuation",
    ) == set()


def test_t4_hardcoded_motion() -> None:
    assert ("T4_HARDCODED_MOTION", "150ms") in _scan("const css = '.btn{transition:all 150ms ease}';")
    assert ("T4_HARDCODED_MOTION", "0.2s") in _scan("const css = '.btn{transition:opacity 0.2s}';")
    assert _scan("const css = '.btn{transition:opacity var(--fx-fast) var(--ease-standard)}';") == set()
    # 无限循环 spinner 放行
    assert _scan("const css = '.spin{animation:spin 760ms linear infinite}';") == set()


def test_t5_hardcoded_theme_name() -> None:
    assert ("T5_HARDCODED_THEME_NAME", "theme === 'dark'") in _scan("if (theme === 'dark') {}")
    assert ("T5_HARDCODED_THEME_NAME", "=== 'eyecare'") in _scan("if (mode === 'eyecare') {}")
    assert _scan("if (themeBase === 'light' || themeBase === 'dark') {}") == set()


def test_t6_undefined_token() -> None:
    assert ("T6_UNDEFINED_TOKEN", "--totally-fake-token") in _scan(
        "const css = '.a{color:var(--totally-fake-token)}';"
    )
    # 官方 token 与本地定义 token 均放行
    assert _scan("const css = ':root{--demo-gap:8px}.a{gap:var(--demo-gap);color:var(--fg)}';") == set()
    # 带官方 token 兜底的外部 iframe 变量放行
    assert _scan("const css = '.a{color:var(--ext-x,var(--accent))}';") == set()


def test_t7_canvas_no_theme_sub() -> None:
    assert ("T7_CANVAS_NO_THEME_SUB", "missing-theme-subscription") in _scan(
        "const ctx = canvas.getContext('2d'); ctx.fillRect(0,0,10,10);"
    )
    assert _scan(
        "const ctx = canvas.getContext('2d'); window.addEventListener('panel:theme-change', () => {});"
    ) == set()
    assert _scan(
        "const chart = createChart(el); const off = subscribeTheme(() => {});"
    ) == set()


def test_t8_high_zindex() -> None:
    assert ("T8_HIGH_ZINDEX", "z-index:999") in _scan("const css = '.pop{z-index:999}';")
    assert _scan("const css = '.pop{z-index:100}';") == set()
    assert _scan("const css = '.pop{z-index:var(--z-drawer)}';") == set()
