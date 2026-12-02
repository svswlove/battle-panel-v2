# -*- coding: utf-8 -*-
"""前端与静态资源单一来源守卫（批 2b · 2026-12-03 改写）。

改前本文件断言 `/legacy` 与根静态挂载 `engine/web/` 且 `app/web/legacy/shell.html` 逐字对齐；
批 2b 已将 K 线 8 个运行时静态脚本与复盘 `review_chart.js` 收编进对应插件目录，
并从 8810 摘除 `/legacy` 与 `engine/web` 静态挂载。

本测试守五件事（全部真实运行，非永真）：
1. `create_app()` 不再挂载 `/legacy` / `legacy_root`，且不指向项目外部目录；
2. `app/web/legacy` 已清理，静态壳内无 `kline_*.js` / `review_chart.js` 重复副本；
3. K 线 8 个运行时脚本 + `VENDOR.md` 均落在 `app/plugins/kline/frontend/` 且通过路由返回 200；
4. 复盘 `review_chart.js` 落在 `app/plugins/review/frontend/vendor/` 且通过路由返回 200；
5. `app/lib/VENDOR.json` 的 `libs` 段哈希与磁盘文件严格一致（无 `web` 残留）。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from starlette.routing import Mount

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core import paths  # noqa: E402
from app.core.main import create_app  # noqa: E402

MANIFEST = PROJECT_ROOT / "app" / "lib" / "VENDOR.json"
LIB_DIR = PROJECT_ROOT / "app" / "lib"
WEB_DIR = PROJECT_ROOT / "app" / "web"
KLINE_FE = PROJECT_ROOT / "app" / "plugins" / "kline" / "frontend"
REVIEW_FE = PROJECT_ROOT / "app" / "plugins" / "review" / "frontend"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_app_does_not_mount_engine_web(tmp_path: Path) -> None:
    """8810 不再挂载 engine/web（`/legacy` 与根静态兜底均已摘除）。"""
    app = create_app(plugins_dir=tmp_path / "empty_plugins", web_dir=paths.WEB_DIR)
    mounts = {r.name: r for r in app.routes if isinstance(r, Mount)}
    assert "legacy" not in mounts, "8810 不应再挂载 /legacy"
    assert "legacy_root" not in mounts, "8810 不应再挂载 legacy_root"
    for name, m in mounts.items():
        directory = getattr(m.app, "directory", None)
        if directory:
            resolved = Path(directory).resolve()
            assert resolved == PROJECT_ROOT.resolve() or PROJECT_ROOT.resolve() in resolved.parents, (
                f"StaticFiles mount {name} 指向项目外部目录: {resolved}"
            )

    with TestClient(app) as client:
        for dead in ("/legacy/", "/legacy/shell.html", "/kline_lc.js", "/vendor/jquery.min.js"):
            assert client.get(dead).status_code == 404, f"{dead} 应已下线（返回 404）"


def test_no_legacy_copies_under_app_web() -> None:
    """app/web 下不得残留 legacy/ 目录及重复业务静态脚本。"""
    assert not (WEB_DIR / "legacy").exists(), "app/web/legacy 应已清理"
    for pattern in ("kline_*.js", "review_chart.js"):
        found = list(WEB_DIR.rglob(pattern))
        assert found == [], f"app/web 下发现多余副本: {found}"


def test_kline_vendored_assets_single_source_and_served() -> None:
    """K 线 8 个运行时脚本全部在插件目录内单源托管，且 HTTP 200 可取。"""
    expected_urls = [
        "/plugins/kline/frontend/vendor/lightweight-charts.standalone.production.js",
        "/plugins/kline/frontend/vendor/lightweight-charts-drawing.umd.js",
        "/plugins/kline/frontend/vendor/jquery.min.js",
        "/plugins/kline/frontend/vendor/hqchart.umychart.min.js",
        "/plugins/kline/frontend/legacy/kline_lc.js",
        "/plugins/kline/frontend/legacy/kline_quote5.js",
        "/plugins/kline/frontend/legacy/kline_f10.js",
        "/plugins/kline/frontend/legacy/kline_order.js",
    ]
    assert (KLINE_FE / "vendor" / "VENDOR.md").is_file(), "缺少 VENDOR.md"
    loader_src = (KLINE_FE / "legacy_modal.js").read_text(encoding="utf-8")
    assert "'/kline_lc.js" not in loader_src and "'/vendor/" not in loader_src, (
        "legacy_modal.js 仍引用根静态路径"
    )
    for url in expected_urls:
        rel = url.split("/plugins/kline/frontend/", 1)[1]
        assert (KLINE_FE / rel).is_file(), f"缺少插件静态文件: {rel}"
        assert url in loader_src, f"legacy_modal.js 未引用: {url}"

    app = create_app(web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        for url in expected_urls:
            resp = client.get(url)
            assert resp.status_code == 200, f"{url} 返回 {resp.status_code}"
            assert len(resp.content) > 1000, f"{url} 内容异常过短"


def test_review_chart_single_source_and_served() -> None:
    """复盘图表组件 review_chart.js 落在 review 插件内，路径对齐且 HTTP 200。"""
    vfile = REVIEW_FE / "vendor" / "review_chart.js"
    assert vfile.is_file(), "缺少 review/frontend/vendor/review_chart.js"
    src = (REVIEW_FE.parent / "frontend.js").read_text(encoding="utf-8")
    assert "const RVC_SRC = '/plugins/review/frontend/vendor/review_chart.js';" in src
    assert "'/legacy/" not in src

    app = create_app(web_dir=paths.WEB_DIR)
    with TestClient(app) as client:
        resp = client.get("/plugins/review/frontend/vendor/review_chart.js")
        assert resp.status_code == 200 and "RVC" in resp.text


def test_vendor_libs_manifest_matches_disk() -> None:
    """VENDOR.json 不再包含 web 段，且所有 libs 记录与 app/lib/*.py 磁盘哈希一致。"""
    mf = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert "web" not in mf, "VENDOR.json 不应再保留 web 段"
    libs = mf.get("libs") or {}
    assert len(libs) == 6
    for name, rec in libs.items():
        disk_file = LIB_DIR / f"{name}.py"
        assert disk_file.is_file(), f"缺少随包口径库: {disk_file}"
        expect = rec.get("local_sha256") or rec.get("source_sha256")
        assert _sha256(disk_file) == expect, f"{name}.py 哈希与 VENDOR.json 不符"
