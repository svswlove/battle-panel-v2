# -*- coding: utf-8 -*-
"""主题规范静态守门（T1–T8）与存量棘轮扫描器（零外部依赖）。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KNOWN_RULES = frozenset({
    "T1_RAW_HEX", "T2_RAW_RGBA", "T3_CUSTOM_SCROLLBAR", "T4_HARDCODED_MOTION",
    "T5_HARDCODED_THEME_NAME", "T6_UNDEFINED_TOKEN", "T7_CANVAS_NO_THEME_SUB", "T8_HIGH_ZINDEX",
})
ZERO_EXEMPTION_PLUGINS = frozenset({"daxiao", "valuation", "news"})
LEGACY_PLUGIN_IDS = frozenset({
    "alert", "amv", "concept", "dashboard", "emotion", "event", "intraday", "kline",
    "ops", "paper", "review", "score", "sector", "selection", "thermometer", "watchlist",
})
_EXCLUDED_DIRS = frozenset({"vendor", "tests", "legacy", "__pycache__"})

_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_LINE_COMMENT_RE = re.compile(r"(?<!:)//[^\n]*")
_HEX_RE = re.compile(r"(?<![0-9a-zA-Z_&$])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
_RGBA_RE = re.compile(r"\b(?:rgba?|hsla?)\(\s*\d")
_SCROLLBAR_RE = re.compile(r"::-webkit-scrollbar")
_MOTION_PROP_RE = re.compile(r"(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*([^;}\n\"'`]+)", re.IGNORECASE)
_MOTION_TIME_RE = re.compile(r"\b(\d+(?:\.\d+)?)(ms|s)\b", re.IGNORECASE)
_THEME_NAME_CMP_RE = re.compile(
    r"""(?:\b(?:dataset\.theme|currentTheme|activeTheme|themeId|themeName|theme)\s*(?:===|!==|==|!=)\s*['"](?:dark|light|eyecare)['"]"""
    r"""|(?:===|!==|==|!=)\s*['"]eyecare['"]"""
    r"""|\[data-theme\s*=\s*['"](?:dark|light|eyecare)['"]\])"""
)
_VAR_REF_RE = re.compile(r"var\(\s*(--[a-z][a-z0-9-]*)(\s*,\s*([^)]+))?\)")
_VAR_DEF_RE = re.compile(r"(--[a-z][a-z0-9-]*)\s*:")
_VAR_SET_RE = re.compile(r"""setProperty\(\s*['"](--[a-z][a-z0-9-]*)['"]|\[\s*['"](--[a-z][a-z0-9-]*)['"]\s*,\s*['"]--""")
_ZINDEX_RE = re.compile(r"z-index\s*:\s*(\d+)", re.IGNORECASE)
_CANVAS_DRAW_RE = re.compile(r"""getContext\(\s*['"]2d['"]\s*\)|createChart\(""")
_THEME_SUB_RE = re.compile(r"""subscribeTheme\(|panel:theme-change|watchTheme\(""")


def _strip_comments(source: str) -> str:
    return _LINE_COMMENT_RE.sub("", _BLOCK_COMMENT_RE.sub("", source))


def load_official_tokens(root: Path | None = None) -> set[str]:
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    tokens: set[str] = set()
    for rel in ("app/web/themes.css", "app/web/shell.css", "app/web/shared/components.css", "app/web/themes/base_craft.css"):
        cf = base / rel
        if cf.is_file():
            tokens.update(_VAR_DEF_RE.findall(cf.read_text(encoding="utf-8", errors="replace")))
    catalog_path = base / "themes" / "schema" / "tokens.catalog.json"
    if catalog_path.is_file():
        try:
            tok_map = json.loads(catalog_path.read_text(encoding="utf-8")).get("tokens")
            if isinstance(tok_map, dict):
                tokens.update(k for k in tok_map if isinstance(k, str) and k.startswith("--"))
        except Exception:
            pass
    return tokens


def _collect_local_tokens(sources: list[str]) -> set[str]:
    local: set[str] = set()
    for src in sources:
        local.update(_VAR_DEF_RE.findall(src))
        for m in _VAR_SET_RE.finditer(src):
            if tok := (m.group(1) or m.group(2)):
                local.add(tok)
    return local


def _is_nonzero_duration(val_str: str) -> bool:
    try:
        return float(val_str) > 0.0
    except ValueError:
        return False


def scan_frontend_source(
    source: str, rel_path: str, plugin_id: str, *,
    official_tokens: set[str] | None = None, local_tokens: set[str] | None = None, check_canvas_sub: bool = True,
) -> set[tuple[str, str, str]]:
    hits: set[tuple[str, str, str]] = set()
    cleaned = _strip_comments(source)

    for m in _HEX_RE.finditer(cleaned):
        hits.add((rel_path, "T1_RAW_HEX", m.group(0).lower()))
    for m in _RGBA_RE.finditer(cleaned):
        hits.add((rel_path, "T2_RAW_RGBA", f"{m.group(0).split('(')[0].lower()}(...)"))

    if _SCROLLBAR_RE.search(cleaned):
        if not (plugin_id == "valuation" and rel_path.replace("\\", "/").endswith("valuation/frontend/skin.js") and "var(--sb-" in cleaned):
            hits.add((rel_path, "T3_CUSTOM_SCROLLBAR", "::-webkit-scrollbar"))

    for m in _MOTION_PROP_RE.finditer(cleaned):
        val = m.group(1)
        if m.group(0).lower().startswith("animation") and "infinite" in val.lower():
            continue
        for tm in _MOTION_TIME_RE.finditer(val):
            num_s, unit = tm.group(1), tm.group(2).lower()
            if _is_nonzero_duration(num_s):
                hits.add((rel_path, "T4_HARDCODED_MOTION", f"{num_s}{unit}"))

    for m in _THEME_NAME_CMP_RE.finditer(cleaned):
        hits.add((rel_path, "T5_HARDCODED_THEME_NAME", m.group(0)))

    if official_tokens is not None:
        known = official_tokens | (local_tokens or _collect_local_tokens([cleaned]))
        for m in _VAR_REF_RE.finditer(cleaned):
            tok = m.group(1)
            if tok in known:
                continue
            if any(fb in known for fb in re.findall(r"--[a-z][a-z0-9-]*", m.group(3) or "")):
                continue
            hits.add((rel_path, "T6_UNDEFINED_TOKEN", tok))

    if check_canvas_sub and _CANVAS_DRAW_RE.search(cleaned) and not _THEME_SUB_RE.search(cleaned):
        hits.add((rel_path, "T7_CANVAS_NO_THEME_SUB", "missing-theme-subscription"))

    for m in _ZINDEX_RE.finditer(cleaned):
        if (z := int(m.group(1))) > 200:
            hits.add((rel_path, "T8_HIGH_ZINDEX", f"z-index:{z}"))
    return hits


def _iter_plugin_frontend_files(plugin_dir: Path) -> list[Path]:
    files = [plugin_dir / "frontend.js"] if (plugin_dir / "frontend.js").is_file() else []
    fe_dir = plugin_dir / "frontend"
    if fe_dir.is_dir():
        files.extend(js for js in sorted(fe_dir.rglob("*.js")) if not any(p in _EXCLUDED_DIRS for p in js.relative_to(fe_dir).parts))
    return sorted(files)


def scan_plugin_dir(plugin_dir: Path, root: Path, official_tokens: set[str]) -> set[tuple[str, str, str]]:
    plugin_id, files = plugin_dir.name, _iter_plugin_frontend_files(plugin_dir)
    if not files:
        return set()
    sources = [(f, f.relative_to(root).as_posix(), f.read_text(encoding="utf-8", errors="replace")) for f in files]
    local_tokens = _collect_local_tokens([_strip_comments(s) for _, _, s in sources])
    hits: set[tuple[str, str, str]] = set()
    has_canvas = has_theme_sub = False
    for _, rel, src in sources:
        cleaned = _strip_comments(src)
        has_canvas = has_canvas or bool(_CANVAS_DRAW_RE.search(cleaned))
        has_theme_sub = has_theme_sub or bool(_THEME_SUB_RE.search(cleaned))
        hits.update(scan_frontend_source(src, rel, plugin_id, official_tokens=official_tokens, local_tokens=local_tokens, check_canvas_sub=False))
    if has_canvas and not has_theme_sub:
        hits.add((f"app/plugins/{plugin_id}/frontend.js", "T7_CANVAS_NO_THEME_SUB", "missing-theme-subscription"))
    return hits


def scan_all_plugins(root: Path | None = None) -> set[tuple[str, str, str]]:
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    plugins_dir = base / "app" / "plugins"
    if not plugins_dir.is_dir():
        return set()
    official_tokens = load_official_tokens(base)
    all_hits: set[tuple[str, str, str]] = set()
    for pdir in sorted(plugins_dir.iterdir()):
        if pdir.is_dir() and (pdir / "plugin.json").is_file():
            all_hits.update(scan_plugin_dir(pdir, base, official_tokens))
    return all_hits


def plugin_id_from_rel_path(rel_path: str) -> str:
    parts = rel_path.replace("\\", "/").split("/")
    return parts[2] if len(parts) >= 3 and parts[0] == "app" and parts[1] == "plugins" else ""


def write_baseline(root: Path | None = None, out_path: Path | None = None) -> dict:
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    target = out_path if out_path is not None else (base / "tools" / "theme_guard_baseline.json")
    hits = sorted(scan_all_plugins(base))
    if non_legacy := [h for h in hits if plugin_id_from_rel_path(h[0]) not in LEGACY_PLUGIN_IDS]:
        raise RuntimeError("零豁免插件存在主题规范违规，禁止写入基线：\n" + "\n".join(f"  - {h}" for h in non_legacy))
    doc = {
        "version": 1,
        "note": "存量旧插件主题规范棘轮基线：只许删减、禁止新增；daxiao / valuation / news 及新插件零豁免。",
        "entries": [[rel, rule, sym] for rel, rule, sym in hits],
    }
    target.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(__file__).resolve().parents[2]
    if "--write-baseline" in args:
        doc = write_baseline(root)
        print(f"Wrote {len(doc['entries'])} baseline entries to tools/theme_guard_baseline.json")
        return 0
    hits = sorted(scan_all_plugins(root))
    print(f"Total theme guard findings: {len(hits)}")
    by_plugin: dict[str, int] = {}
    for rel, _, _ in hits:
        pid = plugin_id_from_rel_path(rel)
        by_plugin[pid] = by_plugin.get(pid, 0) + 1
    for pid, cnt in sorted(by_plugin.items()):
        print(f"  {pid}: {cnt}{' [ZERO-EXEMPTION!]' if pid not in LEGACY_PLUGIN_IDS else ''}")
    for rel, rule, sym in hits:
        if plugin_id_from_rel_path(rel) not in LEGACY_PLUGIN_IDS:
            print(f"  ! {rel} | {rule} | {sym}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
