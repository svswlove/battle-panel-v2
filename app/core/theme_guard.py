# -*- coding: utf-8 -*-
"""主题规范静态守门（T1–T8）与存量棘轮扫描器。

设计原则：
- 零外部依赖，纯 Python stdlib；
- 深度扫描 `app/plugins/<id>/frontend.js` 及 `app/plugins/<id>/frontend/**/*.js`
  （跳过 `vendor/`、`tests/`、`legacy/`、`__pycache__/`）；
- 8 条规则：
  T1_RAW_HEX              禁止裸十六进制色值（#RGB / #RRGGBB / #RRGGBBAA）
  T2_RAW_RGBA             禁止裸 rgb()/rgba()/hsl()/hsla() 数值色
  T3_CUSTOM_SCROLLBAR     禁止插件私自覆盖 ::-webkit-scrollbar（特例：valuation/frontend/skin.js 透传 --sb-*）
  T4_HARDCODED_MOTION     禁止 transition/animation 硬编码非零 ms/s 时长（应使用 --fx-fast/--fx-normal 等）
  T5_HARDCODED_THEME_NAME 禁止按具体主题名分支（dark/light/eyecare，应读 data-theme-base 或 CSS token）
  T6_UNDEFINED_TOKEN      禁止 var(--xxx) 引用未在官方 token 目录或本插件内定义的变量
  T7_CANVAS_NO_THEME_SUB  含 Canvas/图表绘制的插件必须订阅主题变化（subscribeTheme / panel:theme-change / watchTheme）
  T8_HIGH_ZINDEX          禁止插件私写 z-index > 200（须使用 --z-* 或 <= 200）
- 存量旧插件的旧债冻结在 `tools/theme_guard_baseline.json`（只许减、禁增新项）；
- `daxiao`、`valuation`、`news` 及任何未来新增插件**零豁免**。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

KNOWN_RULES = frozenset({
    "T1_RAW_HEX",
    "T2_RAW_RGBA",
    "T3_CUSTOM_SCROLLBAR",
    "T4_HARDCODED_MOTION",
    "T5_HARDCODED_THEME_NAME",
    "T6_UNDEFINED_TOKEN",
    "T7_CANVAS_NO_THEME_SUB",
    "T8_HIGH_ZINDEX",
})

# 零豁免插件：已对齐示范页 + 待重构页；任何不在此集合且不在 LEGACY_PLUGIN_IDS 的未来新插件同样零豁免
ZERO_EXEMPTION_PLUGINS = frozenset({"daxiao", "valuation", "news"})

# 冻结的存量旧插件清单（只允许从 baseline 中缩减，不允许新增插件进入豁免名单）
LEGACY_PLUGIN_IDS = frozenset({
    "alert",
    "amv",
    "concept",
    "dashboard",
    "emotion",
    "event",
    "intraday",
    "kline",
    "ops",
    "paper",
    "review",
    "score",
    "sector",
    "selection",
    "thermometer",
    "watchlist",
})

_EXCLUDED_DIRS = frozenset({"vendor", "tests", "legacy", "__pycache__"})

_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_LINE_COMMENT_RE = re.compile(r"(?<!:)//[^\n]*")

_HEX_RE = re.compile(
    r"(?<![0-9a-zA-Z_&$])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])"
)
_RGBA_RE = re.compile(r"\b(?:rgba?|hsla?)\(\s*\d")
_SCROLLBAR_RE = re.compile(r"::-webkit-scrollbar")
_MOTION_PROP_RE = re.compile(
    r"(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*([^;}\n\"'`]+)",
    re.IGNORECASE,
)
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
    """移除 JS/CSS 块注释与行注释（保留 URL 中的 http://）。"""
    no_block = _BLOCK_COMMENT_RE.sub("", source)
    return _LINE_COMMENT_RE.sub("", no_block)


def load_official_tokens(root: Path | None = None) -> set[str]:
    """收集官方主题 token 集合（themes.css + shell.css + components.css + base_craft.css + tokens.catalog.json）。"""
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    tokens: set[str] = set()

    css_files = [
        base / "app" / "web" / "themes.css",
        base / "app" / "web" / "shell.css",
        base / "app" / "web" / "shared" / "components.css",
        base / "app" / "web" / "themes" / "base_craft.css",
    ]
    for cf in css_files:
        if cf.is_file():
            txt = cf.read_text(encoding="utf-8", errors="replace")
            tokens.update(_VAR_DEF_RE.findall(txt))

    catalog_path = base / "themes" / "schema" / "tokens.catalog.json"
    if catalog_path.is_file():
        try:
            cat = json.loads(catalog_path.read_text(encoding="utf-8"))
            tok_map = cat.get("tokens")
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
            tok = m.group(1) or m.group(2)
            if tok:
                local.add(tok)
    return local


def _is_nonzero_duration(val_str: str) -> bool:
    try:
        return float(val_str) > 0.0
    except ValueError:
        return False


def scan_frontend_source(
    source: str,
    rel_path: str,
    plugin_id: str,
    *,
    official_tokens: set[str] | None = None,
    local_tokens: set[str] | None = None,
    check_canvas_sub: bool = True,
) -> set[tuple[str, str, str]]:
    """对单份插件前端 JS 源码做主题规范静态扫描，返回 (rel_path, rule_id, symbol) 集合。"""
    hits: set[tuple[str, str, str]] = set()
    cleaned = _strip_comments(source)

    # T1: 裸 hex
    for m in _HEX_RE.finditer(cleaned):
        hits.add((rel_path, "T1_RAW_HEX", m.group(0).lower()))

    # T2: 裸 rgb/rgba/hsl/hsla
    for m in _RGBA_RE.finditer(cleaned):
        fn = m.group(0).split("(")[0].lower()
        hits.add((rel_path, "T2_RAW_RGBA", f"{fn}(...)"))

    # T3: 私自定制 ::-webkit-scrollbar
    if _SCROLLBAR_RE.search(cleaned):
        is_valuation_skin_bridge = (
            plugin_id == "valuation"
            and rel_path.replace("\\", "/").endswith("valuation/frontend/skin.js")
            and "var(--sb-" in cleaned
        )
        if not is_valuation_skin_bridge:
            hits.add((rel_path, "T3_CUSTOM_SCROLLBAR", "::-webkit-scrollbar"))

    # T4: 硬编码非零 transition/animation 时长（放行无限循环 spinner/pulse 关键帧动画）
    for m in _MOTION_PROP_RE.finditer(cleaned):
        full = m.group(0).lower()
        val = m.group(1)
        if full.startswith("animation") and "infinite" in val.lower():
            continue
        for tm in _MOTION_TIME_RE.finditer(val):
            num_s, unit = tm.group(1), tm.group(2).lower()
            if _is_nonzero_duration(num_s):
                hits.add((rel_path, "T4_HARDCODED_MOTION", f"{num_s}{unit}"))

    # T5: 硬编码主题名分支
    for m in _THEME_NAME_CMP_RE.finditer(cleaned):
        hits.add((rel_path, "T5_HARDCODED_THEME_NAME", m.group(0)))

    # T6: 引用未定义 CSS token（若显式带官方/本地 token 兜底 var(--x, var(--accent)) 则放行）
    if official_tokens is not None:
        known = official_tokens | (local_tokens or _collect_local_tokens([cleaned]))
        for m in _VAR_REF_RE.finditer(cleaned):
            tok = m.group(1)
            if tok in known:
                continue
            fallback = m.group(3) or ""
            if any(fb in known for fb in re.findall(r"--[a-z][a-z0-9-]*", fallback)):
                continue
            hits.add((rel_path, "T6_UNDEFINED_TOKEN", tok))

    # T7: 单文件自检（整插件扫描时会由 scan_plugin_dir 聚合判断）
    if check_canvas_sub and _CANVAS_DRAW_RE.search(cleaned) and not _THEME_SUB_RE.search(cleaned):
        hits.add((rel_path, "T7_CANVAS_NO_THEME_SUB", "missing-theme-subscription"))

    # T8: z-index > 200
    for m in _ZINDEX_RE.finditer(cleaned):
        z = int(m.group(1))
        if z > 200:
            hits.add((rel_path, "T8_HIGH_ZINDEX", f"z-index:{z}"))

    return hits


def _iter_plugin_frontend_files(plugin_dir: Path) -> list[Path]:
    files: list[Path] = []
    entry = plugin_dir / "frontend.js"
    if entry.is_file():
        files.append(entry)
    fe_dir = plugin_dir / "frontend"
    if fe_dir.is_dir():
        for js in sorted(fe_dir.rglob("*.js")):
            rel_parts = js.relative_to(fe_dir).parts
            if any(part in _EXCLUDED_DIRS for part in rel_parts):
                continue
            files.append(js)
    return sorted(files)


def scan_plugin_dir(
    plugin_dir: Path,
    root: Path,
    official_tokens: set[str],
) -> set[tuple[str, str, str]]:
    """扫描单个插件目录的前端 JS 文件。"""
    plugin_id = plugin_dir.name
    files = _iter_plugin_frontend_files(plugin_dir)
    if not files:
        return set()

    sources: list[tuple[Path, str, str]] = []
    for f in files:
        rel = f.relative_to(root).as_posix()
        src = f.read_text(encoding="utf-8", errors="replace")
        sources.append((f, rel, src))

    local_tokens = _collect_local_tokens([_strip_comments(s) for _, _, s in sources])
    hits: set[tuple[str, str, str]] = set()

    has_canvas = False
    has_theme_sub = False
    for _, rel, src in sources:
        cleaned = _strip_comments(src)
        if _CANVAS_DRAW_RE.search(cleaned):
            has_canvas = True
        if _THEME_SUB_RE.search(cleaned):
            has_theme_sub = True
        hits.update(
            scan_frontend_source(
                src,
                rel,
                plugin_id,
                official_tokens=official_tokens,
                local_tokens=local_tokens,
                check_canvas_sub=False,
            )
        )

    if has_canvas and not has_theme_sub:
        entry_rel = f"app/plugins/{plugin_id}/frontend.js"
        hits.add((entry_rel, "T7_CANVAS_NO_THEME_SUB", "missing-theme-subscription"))

    return hits


def scan_all_plugins(root: Path | None = None) -> set[tuple[str, str, str]]:
    """扫描 app/plugins/<id>/ 全部插件前端文件。"""
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    plugins_dir = base / "app" / "plugins"
    if not plugins_dir.is_dir():
        return set()
    official_tokens = load_official_tokens(base)
    all_hits: set[tuple[str, str, str]] = set()
    for pdir in sorted(plugins_dir.iterdir()):
        if not pdir.is_dir() or not (pdir / "plugin.json").is_file():
            continue
        all_hits.update(scan_plugin_dir(pdir, base, official_tokens))
    return all_hits


def plugin_id_from_rel_path(rel_path: str) -> str:
    parts = rel_path.replace("\\", "/").split("/")
    if len(parts) >= 3 and parts[0] == "app" and parts[1] == "plugins":
        return parts[2]
    return ""


def write_baseline(root: Path | None = None, out_path: Path | None = None) -> dict:
    """生成当前存量违规棘轮基线（仅允许记录 LEGACY_PLUGIN_IDS 下的存量项）。"""
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    target = out_path if out_path is not None else (base / "tools" / "theme_guard_baseline.json")
    hits = sorted(scan_all_plugins(base))
    non_legacy = [h for h in hits if plugin_id_from_rel_path(h[0]) not in LEGACY_PLUGIN_IDS]
    if non_legacy:
        raise RuntimeError(
            "零豁免插件存在主题规范违规，禁止写入基线：\n"
            + "\n".join(f"  - {h}" for h in non_legacy)
        )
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
    for rel, rule, sym in hits:
        pid = plugin_id_from_rel_path(rel)
        by_plugin[pid] = by_plugin.get(pid, 0) + 1
    for pid, cnt in sorted(by_plugin.items()):
        tag = " [ZERO-EXEMPTION!]" if pid not in LEGACY_PLUGIN_IDS else ""
        print(f"  {pid}: {cnt}{tag}")
    for rel, rule, sym in hits:
        if plugin_id_from_rel_path(rel) not in LEGACY_PLUGIN_IDS:
            print(f"  ! {rel} | {rule} | {sym}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
