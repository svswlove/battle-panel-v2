# -*- coding: utf-8 -*-
"""`backend.mount` 契约测试（2026-10-23 新增）。

旧面板前端请求根路径 `/api/<名>`，兼容插件需要挂到 `/api` 而不是 `/api/p/<id>`。
这条机制有两个必须锁住的点：取值只能是 plugin/root；根路径不能被两个插件抢。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.contract import ContractError, validate_manifest  # noqa: E402
from app.core.main import create_app  # noqa: E402


def _manifest(**backend_extra) -> dict:
    m = {
        "manifest_version": 1,
        "id": "compat_probe",
        "name": "探测",
        "version": "0.0.1",
        "min_core_version": "0.1.0",
        "enabled": True,
        "kind": "compat",
        "backend": {"module": "backend", "entry": "register"},
        "data": {"read": [], "write": []},
    }
    m["backend"].update(backend_extra)
    return m


def _dir(tmp_path: Path) -> Path:
    d = tmp_path / "compat_probe"
    d.mkdir()
    return d


def test_mount_defaults_to_plugin(tmp_path: Path) -> None:
    m = validate_manifest(_manifest(), _dir(tmp_path))
    assert m.backend.mount == "plugin"


def test_mount_accepts_root(tmp_path: Path) -> None:
    m = validate_manifest(_manifest(mount="root"), _dir(tmp_path))
    assert m.backend.mount == "root"


@pytest.mark.parametrize("bad", ["api", "ROOT2", "", 1, None])
def test_mount_rejects_unknown(tmp_path: Path, bad) -> None:
    with pytest.raises(ContractError):
        validate_manifest(_manifest(mount=bad), _dir(tmp_path))


def _write_plugin(
    base: Path,
    plugin_id: str,
    mount: str,
    routes: list[tuple[str, str]],
) -> Path:
    """在 tmp_path 下生成可被 create_app() 真实加载的最小插件目录。"""
    pdir = base / plugin_id
    pdir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "manifest_version": 1,
        "id": plugin_id,
        "name": plugin_id,
        "version": "0.1.0",
        "min_core_version": "0.1.0",
        "enabled": True,
        "kind": "compat" if mount == "root" else "panel",
        "backend": {"module": "backend", "entry": "register", "mount": mount},
        "data": {"read": [], "write": []},
    }
    (pdir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    lines = [
        "from fastapi import APIRouter",
        "def register(ctx):",
        "    r = APIRouter()",
    ]
    for idx, (method, path) in enumerate(routes):
        m = method.lower()
        lines.extend([
            f"    @r.{m}({path!r})",
            f"    def _ep_{idx}():",
            f"        return {{'plugin': {plugin_id!r}, 'method': {m!r}, 'path': {path!r}}}",
        ])
    lines.append("    return r")
    (pdir / "backend.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return pdir


def test_root_mount_registers_at_api_prefix(tmp_path: Path) -> None:
    """真走 create_app()：mount=root 挂到 /api/<path>，mount=plugin 挂到 /api/p/<id>/<path>。"""
    _write_plugin(tmp_path, "compat_probe", "root", [("get", "/gates")])
    _write_plugin(tmp_path, "normal_probe", "plugin", [("get", "/ping")])

    with TestClient(create_app(plugins_dir=tmp_path)) as client:
        r_root = client.get("/api/gates")
        assert r_root.status_code == 200
        assert r_root.json() == {"plugin": "compat_probe", "method": "get", "path": "/gates"}
        # root 插件不得双挂到 /api/p/<id>/
        assert client.get("/api/p/compat_probe/gates").status_code == 404

        r_plugin = client.get("/api/p/normal_probe/ping")
        assert r_plugin.status_code == 200
        assert r_plugin.json() == {"plugin": "normal_probe", "method": "get", "path": "/ping"}
        assert client.get("/api/ping").status_code == 404


def test_conflict_detection_logic(tmp_path: Path) -> None:
    """真走 create_app()：两个 root 插件抢同一路径 → 必须抛 RuntimeError（不静默覆盖）。"""
    _write_plugin(tmp_path, "compat_a", "root", [("get", "/gates")])
    _write_plugin(tmp_path, "compat_b", "root", [("get", "/gates")])

    with pytest.raises(RuntimeError) as excinfo:
        create_app(plugins_dir=tmp_path)
    msg = str(excinfo.value)
    assert "根路径冲突" in msg
    assert "compat_a" in msg and "compat_b" in msg and "/api/gates" in msg


def test_root_mount_distinct_paths_coexist(tmp_path: Path) -> None:
    """两个 root 插件注册不同路径时可共存，各自返回正确归属。"""
    _write_plugin(tmp_path, "compat_a", "root", [("get", "/alpha")])
    _write_plugin(tmp_path, "compat_b", "root", [("get", "/beta")])

    with TestClient(create_app(plugins_dir=tmp_path)) as client:
        assert client.get("/api/alpha").json()["plugin"] == "compat_a"
        assert client.get("/api/beta").json()["plugin"] == "compat_b"


def test_root_mount_same_plugin_multiple_methods_allowed(tmp_path: Path) -> None:
    """同一 root 插件在同一路径同时注册 GET 与 POST 不得误报冲突。"""
    _write_plugin(tmp_path, "compat_dual", "root", [("get", "/items"), ("post", "/items")])

    with TestClient(create_app(plugins_dir=tmp_path)) as client:
        assert client.get("/api/items").json()["method"] == "get"
        assert client.post("/api/items").json()["method"] == "post"
