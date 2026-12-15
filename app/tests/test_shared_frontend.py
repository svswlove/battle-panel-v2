# -*- coding: utf-8 -*-
"""app/web/shared 前端共享层路由、主题 token 纪律与 Node 纯函数测试。"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import paths
from app.core.main import create_app

ROOT = Path(__file__).resolve().parents[2]
SHARED_DIR = ROOT / "app" / "web" / "shared"
THEMES_CSS = ROOT / "app" / "web" / "themes.css"
SHELL_CSS = ROOT / "app" / "web" / "shell.css"
NODE_TEST = ROOT / "app" / "tests" / "js" / "shared_utils.test.mjs"


def test_shared_assets_served_with_no_cache_headers() -> None:
    app = create_app(web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        for url in (
            "/web/shared/format.js",
            "/web/shared/dom.js",
            "/web/shared/http.js",
            "/web/shared/svg.js",
            "/web/shared/quad_celestial.js",
            "/web/shared/quad_geom.js",
            "/static/shared/components.css",
            "/static/shared/quad_celestial.css",
        ):
            resp = client.get(url)
            assert resp.status_code == 200, f"{url} -> {resp.status_code}"
            assert "no-cache" in resp.headers.get("cache-control", "")


def test_shared_assets_have_no_raw_colors_and_use_defined_tokens() -> None:
    defined_tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", THEMES_CSS.read_text(encoding="utf-8")))
    defined_tokens |= set(re.findall(r"(--[a-z0-9-]+)\s*:", SHELL_CSS.read_text(encoding="utf-8")))

    for path in sorted(SHARED_DIR.iterdir()):
        if not path.is_file():
            continue
        src = path.read_text(encoding="utf-8")
        assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), f"裸 hex 出现于 {path.name}"
        assert not re.findall(r"rgba?\([^)]*\)", src), f"裸 rgb/rgba 出现于 {path.name}"
        used = {t for t, fallback in re.findall(r"var\((--[a-z0-9-]+)(\s*,)?", src) if not fallback}
        local_tokens = set(re.findall(r"(--[a-z0-9-]+)\s*:", src))
        missing = sorted(t for t in used if t not in defined_tokens and t not in local_tokens)
        assert not missing, f"{path.name} 引用未定义 token: {missing}"


def test_shared_utils_node_suite() -> None:
    node = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
    if not Path(node).exists() and shutil.which("node") is None:
        pytest.skip("node unavailable")
    proc = subprocess.run([node, str(NODE_TEST)], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")
    assert "shared_utils.test.mjs OK" in proc.stdout
