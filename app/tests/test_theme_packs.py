# -*- coding: utf-8 -*-
"""作战面板 v2 开源主题包 SDK 契约与可读性护栏测试。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.main import create_app


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
THEMES_DIR = WEB / "themes"
PACKS_DIR = THEMES_DIR / "packs"
THEMES_CSS = WEB / "themes.css"

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RGBA_RE = re.compile(r"rgba?\([^)]*\)")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


def _parse_hex(val: str) -> tuple[int, int, int]:
    h = val.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rel_lum(rgb: tuple[int, int, int]) -> float:
    def _c(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = rgb
    return 0.2126 * _c(r) + 0.7152 * _c(g) + 0.0722 * _c(b)


def _contrast_ratio(c1: str, c2: str) -> float:
    l1 = _rel_lum(_parse_hex(c1))
    l2 = _rel_lum(_parse_hex(c2))
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def _extract_theme_block(css: str, code: str) -> dict[str, str]:
    m = re.search(rf'\[data-theme="{re.escape(code)}"\]\s*\{{([^}}]*)\}}', css, re.S)
    assert m, f"缺少 [data-theme=\"{code}\"] 区块"
    return {
        k.strip(): v.strip()
        for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))
    }


def test_api_themes_discovery_and_order() -> None:
    """GET /api/themes 自动发现内置三套主题并排除 _template 目录。"""
    app = create_app(plugins_dir=ROOT / "app" / "plugins", web_dir=WEB)
    client = TestClient(app)
    res = client.get("/api/themes")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    ids = [t["id"] for t in body["themes"]]
    assert ids[:3] == ["dark", "light", "eyecare"]
    assert "_template" not in ids
    for item in body["themes"]:
        assert item["base"] in ("dark", "light")
        assert isinstance(item["swatches"], list) and len(item["swatches"]) >= 3
        if item["id"] in ("dark", "light", "eyecare"):
            assert item.get("fxUrl", "").endswith(f"/{item['id']}/fx.js")


def test_theme_packs_schema_and_template_starter() -> None:
    """所有主题包与 _template 起步模板必须符合开源主题包规范。"""
    tpl = PACKS_DIR / "_template"
    for fname in ("theme.json", "tokens.css", "fx.js"):
        assert (tpl / fname).is_file(), f"缺少起步模板文件: _template/{fname}"

    for pdir in sorted(PACKS_DIR.iterdir()):
        if not pdir.is_dir() or pdir.name.startswith(("_", ".")):
            continue
        meta = json.loads((pdir / "theme.json").read_text(encoding="utf-8"))
        assert meta.get("id") == pdir.name and SLUG_RE.match(pdir.name)
        assert meta.get("name") and meta.get("base") in ("dark", "light")
        assert isinstance(meta.get("swatches"), list) and len(meta["swatches"]) >= 3


def test_theme_engine_fx_and_base_craft_contracts() -> None:
    """engine.js、base_craft.css 与所有 packs/*/fx.js 必须零裸色且通过 ESM 语法检查。"""
    craft_css = (THEMES_DIR / "base_craft.css").read_text(encoding="utf-8")
    assert not HEX_RE.findall(craft_css), "base_craft.css 不得出现裸 hex"
    assert not RGBA_RE.findall(craft_css), "base_craft.css 不得出现裸 rgba"

    js_files = [THEMES_DIR / "engine.js", *sorted(PACKS_DIR.glob("*/fx.js"))]
    node_bin = shutil.which("node")
    for jf in js_files:
        src = jf.read_text(encoding="utf-8")
        assert not HEX_RE.findall(src), f"{jf.name} 出现裸 hex"
        assert not RGBA_RE.findall(src), f"{jf.name} 出现裸 rgba"
        if jf.name == "fx.js":
            assert "export function createThemeFx" in src, f"{jf} 缺少 export function createThemeFx"
        if node_bin:
            res = subprocess.run([node_bin, "--check", str(jf)], capture_output=True, text=True)
            assert res.returncode == 0, f"{jf} 语法检查失败:\n{res.stderr}"


def test_ashare_semantics_and_wcag_contrast_guardrail() -> None:
    """严守 A 股红涨绿跌色相与正文 >= 4.5:1 WCAG 对比度。"""
    css = THEMES_CSS.read_text(encoding="utf-8")
    for code in ("dark", "light", "eyecare"):
        toks = _extract_theme_block(css, code)
        for req in ("--bg", "--card", "--fg", "--up", "--down", "--page-glow", "--row-hover", "--card-hairline"):
            assert req in toks, f"{code} 缺少关键 token: {req}"
        ur, ug, ub = _parse_hex(toks["--up"])
        dr, dg, db = _parse_hex(toks["--down"])
        assert ur > ug + 40 and ur > ub + 40, f"{code} --up 不是偏红色: {toks['--up']}"
        assert dg > dr + 20, f"{code} --down 不是偏绿色: {toks['--down']}"
        ratio = _contrast_ratio(toks["--fg"], toks["--card"])
        assert ratio >= 4.5, f"{code} 正文对比度不足 4.5:1 ({ratio:.2f})"
