# -*- coding: utf-8 -*-
"""作战面板 v2 开源主题包 SDK 契约、.zip 导入安全与可读性护栏测试。"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import themes as core_themes
from app.core.main import create_app


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
THEMES_WEB_DIR = WEB / "themes"
LEGACY_PACKS_DIR = THEMES_WEB_DIR / "packs"
REPO_THEMES_DIR = ROOT / "themes"
REPO_PACKS_DIR = REPO_THEMES_DIR / "packs"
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


def _rgb_dist(c1: str, c2: str) -> float:
    r1, g1, b1 = _parse_hex(c1)
    r2, g2, b2 = _parse_hex(c2)
    return ((r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2) ** 0.5


def _extract_theme_block(css: str, code: str) -> dict[str, str]:
    m = re.search(rf'\[data-theme="{re.escape(code)}"\]\s*\{{([^}}]*)\}}', css, re.S)
    assert m, f'缺少 [data-theme="{code}"] 区块'
    return {
        k.strip(): v.strip()
        for k, v in re.findall(r"(--[a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))
    }


def _make_zip(entries: dict[str, str | bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content.encode("utf-8") if isinstance(content, str) else content)
    return buf.getvalue()


def _valid_l1_theme(pack_id: str = "cyber_mint", base: str = "dark") -> dict:
    if base == "light":
        colors = {
            "bg": "#F4F6FA",
            "card": "#FFFFFF",
            "fg": "#111827",
            "accent": "#2563EB",
            "up": "#DC2626",
            "down": "#15803D",
        }
    else:
        colors = {
            "bg": "#0B1020",
            "card": "#131A2E",
            "fg": "#EEF2FF",
            "accent": "#38BDF8",
            "up": "#F43F5E",
            "down": "#22C55E",
        }
    return {
        "schemaVersion": 2,
        "id": pack_id,
        "name": f"Test {pack_id}",
        "base": base,
        "colors": colors,
    }


# ---------------------------------------------------------------- 发现、校验与静态契约


@pytest.fixture(scope="module")
def _theme_app():
    return create_app(plugins_dir=ROOT / "app" / "plugins", web_dir=WEB)


def test_api_themes_discovery_and_order(_theme_app) -> None:
    """GET /api/themes 自动发现 themes/packs 内置三套主题并排除模板目录。"""
    client = TestClient(_theme_app)
    res = client.get("/api/themes")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body.get("invalid") == []
    ids = [t["id"] for t in body["themes"]]
    assert ids[:3] == ["dark", "light", "eyecare"]
    assert "_template" not in ids
    for item in body["themes"]:
        assert item["base"] in ("dark", "light")
        assert isinstance(item["swatches"], list) and len(item["swatches"]) >= 3
        if item["id"] in ("dark", "light", "eyecare"):
            assert item.get("fxUrl", "").startswith(f"/themes/{item['id']}/fx.js")


def test_theme_packs_schema_and_template_starter() -> None:
    """themes/packs、themes/templates 与旧 _template 起步模板均完整合规。"""
    for fname in ("theme.json", "tokens.css", "fx.js"):
        assert (LEGACY_PACKS_DIR / "_template" / fname).is_file()
        assert (REPO_THEMES_DIR / "templates" / "l2-full" / fname).is_file()
    assert (REPO_THEMES_DIR / "templates" / "l1-minimal" / "theme.json").is_file()

    for pdir in sorted(REPO_PACKS_DIR.iterdir()):
        if not pdir.is_dir() or pdir.name.startswith(("_", ".")):
            continue
        meta = json.loads((pdir / "theme.json").read_text(encoding="utf-8"))
        assert meta.get("schemaVersion") == 2
        assert meta.get("id") == pdir.name and SLUG_RE.match(pdir.name)
        assert meta.get("name") and meta.get("base") in ("dark", "light")
        assert isinstance(meta.get("swatches"), list) and len(meta["swatches"]) >= 3


def test_validate_theme_cli_all_strict() -> None:
    """themes/tools/validate_theme.py --all --strict 必须全部通过（exit 0）。"""
    res = subprocess.run(
        [sys.executable, str(REPO_THEMES_DIR / "tools" / "validate_theme.py"), "--all", "--strict"],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert res.returncode == 0, f"validate_theme.py 失败:\n{res.stdout}\n{res.stderr}"


def test_theme_engine_fx_and_base_craft_contracts() -> None:
    """engine.js、derive.js、base_craft.css 与所有 packs/*/fx.js 必须零裸色且通过 ESM 语法检查。"""
    craft_css = (THEMES_WEB_DIR / "base_craft.css").read_text(encoding="utf-8")
    assert not HEX_RE.findall(craft_css), "base_craft.css 不得出现裸 hex"
    assert not RGBA_RE.findall(craft_css), "base_craft.css 不得出现裸 rgba"

    js_files = [
        THEMES_WEB_DIR / "engine.js",
        THEMES_WEB_DIR / "derive.js",
        *sorted(REPO_PACKS_DIR.glob("*/fx.js")),
        *sorted(LEGACY_PACKS_DIR.glob("*/fx.js")),
    ]
    node_bin = shutil.which("node")
    for jf in js_files:
        src = jf.read_text(encoding="utf-8")
        assert not HEX_RE.findall(src), f"{jf} 出现裸 hex"
        assert not RGBA_RE.findall(src), f"{jf} 出现裸 rgba"
        if jf.name == "fx.js":
            assert "export function createThemeFx" in src, f"{jf} 缺少 export function createThemeFx"
        if node_bin:
            res = subprocess.run([node_bin, "--check", str(jf)], capture_output=True, text=True)
            assert res.returncode == 0, f"{jf} 语法检查失败:\n{res.stderr}"


def test_ashare_semantics_wcag_and_light_base_inheritance() -> None:
    """严守 A 股红涨绿跌、WCAG 4.5:1、light 基底真继承与 engine.js onload 等待。"""
    css = THEMES_CSS.read_text(encoding="utf-8")
    assert '[data-theme-base="dark"]' in css, "themes.css 缺少 [data-theme-base='dark'] 继承选择器"
    assert '[data-theme-base="light"]' in css, "themes.css 缺少 [data-theme-base='light'] 继承选择器"
    for code in ("dark", "light", "eyecare"):
        toks = _extract_theme_block(css, code)
        for req in ("--bg", "--card", "--fg", "--up", "--down", "--page-glow", "--row-hover", "--card-hairline", "--sb-thumb", "--focus-ring", "--chart-1", "--chart-2", "--chart-3", "--chart-ref"):
            assert req in toks, f"{code} 缺少关键 token: {req}"
        ur, ug, ub = _parse_hex(toks["--up"])
        dr, dg, db = _parse_hex(toks["--down"])
        assert ur > ug + 40 and ur > ub + 40, f"{code} --up 不是偏红色: {toks['--up']}"
        assert dg > dr + 20, f"{code} --down 不是偏绿色: {toks['--down']}"
        ratio = _contrast_ratio(toks["--fg"], toks["--card"])
        assert ratio >= 4.5, f"{code} 正文对比度不足 4.5:1 ({ratio:.2f})"
        aw_dist = _rgb_dist(toks["--accent"], toks["--warn"])
        assert aw_dist >= 95.0, f"{code} --accent 与 --warn 色差过近 ({aw_dist:.1f})"
        for a_k, b_k in (("--chart-1", "--chart-2"), ("--chart-1", "--chart-3"), ("--chart-2", "--chart-3")):
            cd = _rgb_dist(toks[a_k], toks[b_k])
            assert cd >= 95.0, f"{code} {a_k} 与 {b_k} 多折线撞色 ({cd:.1f})"
        for ck in ("--chart-1", "--chart-2"):
            c_ratio = _contrast_ratio(toks[ck], toks["--card"])
            assert c_ratio >= 3.0, f"{code} {ck} 在卡片底色上对比度不足 3:1 ({c_ratio:.2f})"

    engine_src = (THEMES_WEB_DIR / "engine.js").read_text(encoding="utf-8")
    assert "addEventListener('load'" in engine_src or "onload" in engine_src, "engine.js 应等待 tokens.css onload"
    assert "data-theme-pack-derived" in engine_src, "engine.js 应注入 L1 自动派生 <style data-theme-pack-derived>"


def test_derive_tokens_js_python_parity() -> None:
    """前端 derive.js 与 Python validate_theme.py 的 sRGB 派生结果必须逐键严格一致。"""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not installed")

    validator = core_themes._get_validator()
    for base, colors in (
        ("dark", _valid_l1_theme("p_dark", "dark")["colors"]),
        ("light", _valid_l1_theme("p_light", "light")["colors"]),
        ("light", {**_valid_l1_theme("p_amber", "light")["colors"], "accent": "#9A6324", "warn": "#94600C"}),
        ("light", {**_valid_l1_theme("p_purple", "light")["colors"], "accent": "#9333EA", "warn": "#D26EE1"}),
    ):
        py_tokens = validator.derive_tokens_from_colors(base, colors)
        for ka, kb in (("--chart-1", "--chart-2"), ("--chart-1", "--chart-3"), ("--chart-2", "--chart-3")):
            assert _rgb_dist(py_tokens[ka], py_tokens[kb]) >= 90.0
        derive_url = (THEMES_WEB_DIR / "derive.js").as_uri()
        script = (
            f"import {{ deriveThemeTokens }} from {json.dumps(derive_url)};"
            f"console.log(JSON.stringify(deriveThemeTokens({json.dumps(base)}, {json.dumps(colors)})));"
        )
        res = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True)
        assert res.returncode == 0, f"Node derive.js 执行失败:\n{res.stderr}"
        js_tokens = json.loads(res.stdout)
        for key, py_val in py_tokens.items():
            assert key in js_tokens, f"JS 缺少派生 token: {key}"
            assert str(js_tokens[key]).lower() == str(py_val).lower(), (
                f"{base} 基底 {key} 派生不一致: py={py_val!r} vs js={js_tokens[key]!r}"
            )


# ---------------------------------------------------------------- 多源发现、受控静态、热插拔与 .zip 导入


def test_env_hotplug_invalid_list_and_controlled_asset_serving(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _theme_app) -> None:
    """PANEL_V2_THEMES_DIR 热插拔、损坏包进 invalid 列表、/themes/{id}/{path} 拦截越界与符号链接。"""
    ext_dir = tmp_path / "ext_themes"
    ext_dir.mkdir()

    # 1. 合法热插拔包
    good_dir = ext_dir / "neon_test"
    good_dir.mkdir()
    (good_dir / "theme.json").write_text(json.dumps(_valid_l1_theme("neon_test", "dark")), encoding="utf-8")
    (good_dir / "tokens.css").write_text('[data-theme="neon_test"] { --accent: #38BDF8; }\n', encoding="utf-8")

    # 2. 损坏包（对比度极低）
    bad_dir = ext_dir / "broken_low_contrast"
    bad_dir.mkdir()
    bad_meta = _valid_l1_theme("broken_low_contrast", "dark")
    bad_meta["colors"]["fg"] = "#151C30"  # 与 card #131A2E 对比度不足 4.5:1
    (bad_dir / "theme.json").write_text(json.dumps(bad_meta), encoding="utf-8")

    monkeypatch.setenv("PANEL_V2_THEMES_DIR", str(ext_dir))
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(tmp_path))

    client = TestClient(_theme_app)

    res = client.get("/api/themes")
    assert res.status_code == 200
    body = res.json()
    ids = [t["id"] for t in body["themes"]]
    assert "neon_test" in ids
    assert "broken_low_contrast" not in ids
    invalid_dirs = [x["dir"] for x in body["invalid"]]
    assert "broken_low_contrast" in invalid_dirs

    # 受控静态资源 200
    r_ok = client.get("/themes/neon_test/tokens.css")
    assert r_ok.status_code == 200
    assert "--accent" in r_ok.text

    # 路径遍历与越权后缀拒绝
    assert client.get("/themes/neon_test/..%2F..%2Fpyproject.toml").status_code in (400, 403, 404)
    assert client.get("/themes/neon_test/secret.py").status_code in (403, 404)


def test_zip_import_l1_l2_confirm_security_and_delete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _theme_app) -> None:
    """POST /api/themes/import 覆盖 L1、L2 二次确认、Zip Slip、坏色值、内置保护与 DELETE 卸载。"""
    user_dir = tmp_path / "themes"
    monkeypatch.setenv("PANEL_V2_OUT_DIR", str(tmp_path))
    monkeypatch.delenv("PANEL_V2_THEMES_DIR", raising=False)

    client = TestClient(_theme_app)

    # 1. L1 单文件 .zip 一键导入
    l1_zip = _make_zip({"cyber_mint/theme.json": json.dumps(_valid_l1_theme("cyber_mint", "dark"))})
    r1 = client.post("/api/themes/import", content=l1_zip, headers={"Content-Type": "application/zip"})
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert b1["ok"] is True and b1["theme"]["id"] == "cyber_mint"
    assert (user_dir / "cyber_mint" / "theme.json").is_file()

    # 2. L2 含 fx.js：首次返回 needs_js_confirm=True 且不落盘；?allow_js=1 后放行落盘
    l2_meta = _valid_l1_theme("aurora_fx", "dark")
    l2_meta["scripts"] = {"fx": "fx.js"}
    l2_fx = "export function createThemeFx() { return { tick() {}, burst() {}, destroy() {} }; }\n"
    l2_zip = _make_zip({
        "aurora_fx/theme.json": json.dumps(l2_meta),
        "aurora_fx/fx.js": l2_fx,
    })
    r2 = client.post("/api/themes/import", content=l2_zip, headers={"Content-Type": "application/zip"})
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["ok"] is False and b2.get("needs_js_confirm") is True
    assert not (user_dir / "aurora_fx").exists()

    r2_ok = client.post("/api/themes/import?allow_js=1", content=l2_zip, headers={"Content-Type": "application/zip"})
    assert r2_ok.status_code == 200, r2_ok.text
    assert r2_ok.json()["ok"] is True and r2_ok.json()["theme"]["id"] == "aurora_fx"
    assert (user_dir / "aurora_fx" / "fx.js").is_file()

    # 3. Zip Slip 拒绝 400
    slip_zip = _make_zip({"../evil.txt": "pwn", "theme.json": json.dumps(_valid_l1_theme("evil_slip"))})
    assert client.post("/api/themes/import", content=slip_zip).status_code == 400

    # 4. 红绿反置 / 低对比度拒绝 400
    swapped = _valid_l1_theme("bad_swapped", "dark")
    swapped["colors"]["up"] = "#22C55E"
    swapped["colors"]["down"] = "#F43F5E"
    assert client.post("/api/themes/import", content=_make_zip({"theme.json": json.dumps(swapped)})).status_code == 400

    # 5. 覆盖内置 dark 拒绝 400
    builtin_zip = _make_zip({"theme.json": json.dumps(_valid_l1_theme("dark", "dark"))})
    assert client.post("/api/themes/import", content=builtin_zip).status_code == 400

    # 6. DELETE 卸载用户包成功，拒绝内置包 403
    r_del = client.delete("/api/themes/cyber_mint")
    assert r_del.status_code == 200 and r_del.json()["ok"] is True
    assert not (user_dir / "cyber_mint").exists()

    assert client.delete("/api/themes/dark").status_code == 403


def test_galaxy_flagship_pack_discovery_zip_and_engine_caps(tmp_path: Path, _theme_app) -> None:
    """星河巡礼旗舰包（galaxy）自动发现、字段契约、.zip 打包体检与 engine 能力属性守门。"""
    client = TestClient(_theme_app)
    res = client.get("/api/themes")
    assert res.status_code == 200
    body = res.json()
    ids = [t["id"] for t in body["themes"]]
    assert ids[:3] == ["dark", "light", "eyecare"]
    assert "galaxy" in ids
    g = next(t for t in body["themes"] if t["id"] == "galaxy")
    assert g["base"] == "dark" and g["builtin"] is False
    assert g["name"] == "星河巡礼"
    assert g.get("tokensUrl", "").startswith("/themes/galaxy/tokens.css")
    assert g.get("fxUrl", "").startswith("/themes/galaxy/fx.js")
    assert g.get("ui", {}).get("quadrantFx") == "blackhole"
    assert g.get("motion", {}).get("pageTransition") == "starfield-warp"
    assert g.get("motion", {}).get("clickFx") == "supernova"
    assert g.get("motion", {}).get("cursorFx") == "comet"
    assert g.get("kline", {}).get("trends", {}).get("cloud") == "galaxy"
    assert g.get("kline", {}).get("canvas", {}).get("bg") == "starfield"

    # pack_theme.py 打包为 .paneltheme.zip 并经 validate_theme.py --zip 体检通过
    zip_out = tmp_path / "galaxy.paneltheme.zip"
    r_pack = subprocess.run(
        [sys.executable, str(REPO_THEMES_DIR / "tools" / "pack_theme.py"), str(REPO_PACKS_DIR / "galaxy"), "--out", str(zip_out)],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r_pack.returncode == 0 and zip_out.is_file(), f"pack_theme 失败:\n{r_pack.stdout}\n{r_pack.stderr}"
    r_val = subprocess.run(
        [sys.executable, str(REPO_THEMES_DIR / "tools" / "validate_theme.py"), "--zip", str(zip_out), "--strict"],
        capture_output=True, text=True, cwd=str(ROOT),
    )
    assert r_val.returncode == 0, f"validate_theme --zip 失败:\n{r_val.stdout}\n{r_val.stderr}"

    engine_src = (THEMES_WEB_DIR / "engine.js").read_text(encoding="utf-8")
    for attr in ("data-quadrant-fx", "data-page-transition", "data-cursor-fx", "data-kline-cloud", "data-kline-bg"):
        assert attr in engine_src, f"engine.js 缺少声明式能力属性: {attr}"


def test_theme_persistence_and_antiflash_contracts() -> None:
    """主题持久化与首屏防闪烁契约：禁止未加载清单前误覆写，shell.html 首屏只读同步初始化。"""
    shell_html = (WEB / "shell.html").read_text(encoding="utf-8")
    head_m = re.search(r"<head>([\s\S]*?)</head>", shell_html)
    assert head_m, "shell.html 缺少 <head>"
    head_html = head_m.group(1)
    script_m = re.search(r"<script>([\s\S]*?)</script>", head_html)
    assert script_m, "shell.html <head> 缺少首屏同步防闪烁内联脚本"
    boot_script = script_m.group(1)
    assert head_html.index("/static/themes.css") < head_html.index("<script>"), "防闪烁脚本应在 themes.css 之后注入派生样式"
    assert not HEX_RE.findall(boot_script), "shell.html 首屏防闪烁脚本不得出现裸 hex"
    assert not RGBA_RE.findall(boot_script), "shell.html 首屏防闪烁脚本不得出现裸 rgba"
    assert "localStorage.setItem" not in boot_script, "shell.html 首屏脚本必须只读，禁止覆写 localStorage"
    for marker in ("panel_theme", "shell_theme", "panel_theme_meta", "data-theme", "data-theme-base", "data-theme-pack-derived"):
        assert marker in boot_script, f"shell.html 首屏脚本缺少关键标记: {marker}"

    shell_theme_src = (WEB / "shell_theme.js").read_text(encoding="utf-8")
    assert not HEX_RE.findall(shell_theme_src), "shell_theme.js 不得出现裸 hex"
    assert not RGBA_RE.findall(shell_theme_src), "shell_theme.js 不得出现裸 rgba"
    assert "state.theme = themes[0].code" not in shell_theme_src, "buildThemeSel 禁止静默将未加载的外部主题覆写为首个默认主题"
    for sym in ("export function readPersistedTheme", "syncAfterCatalog", "THEME_META_KEY"):
        assert sym in shell_theme_src, f"shell_theme.js 缺少持久化关键实现: {sym}"

    engine_src = (THEMES_WEB_DIR / "engine.js").read_text(encoding="utf-8")
    for sym in ("isCatalogLoaded", "wasLastCatalogOk", "allowFallback"):
        assert sym in engine_src, f"engine.js 缺少清单就绪状态守卫: {sym}"

    shell_js = (WEB / "shell.js").read_text(encoding="utf-8")
    assert "syncAfterCatalog" in shell_js, "shell.js 应在 loadCatalog 后调用 themeStudio.syncAfterCatalog()"

