# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_skin_packs_api.py · :8819 网关皮肤包管理端点单测。"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import zipfile

from starlette.testclient import TestClient

from tools.agent_arena.mcp_server import build_http_gateway_app, create_default_service
from tools.agent_arena.skin_packs_api import validate_skin_pack_zip_bytes


def _make_zip(pack_id: str = "demo-fox", extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("skin_pack.json", json.dumps({
            "schema_version": 1,
            "id": pack_id,
            "name": "示例灵狐包",
            "version": "1.0.0",
            "author": "test",
            "license": "MIT",
            "skins": [{"id": "fox", "label": "灵狐", "model": "Custom", "badge": "自研"}],
        }, ensure_ascii=False))
        zf.writestr("fox/idle.svg", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"></svg>')
        for k, v in (extra or {}).items():
            zf.writestr(k, v)
    return buf.getvalue()


def test_skin_pack_zip_validator_rejects_bad_files():
    good = _make_zip("fox-ok")
    meta = validate_skin_pack_zip_bytes(good)
    assert meta["id"] == "fox-ok" and meta["skin_count"] == 1

    try:
        validate_skin_pack_zip_bytes(_make_zip("bad-ext", {"hack.py": b"print(1)"}))
        assert False, "should reject .py inside skin pack"
    except ValueError:
        pass

    try:
        validate_skin_pack_zip_bytes(_make_zip("bad-slip", {"../escape.txt": b"x"}))
        assert False, "should reject zip-slip"
    except ValueError:
        pass


def test_gateway_skin_packs_upload_install_uninstall_and_cors(tmp_path: Path, monkeypatch):
    svc = create_default_service(data_dir=str(tmp_path))
    app = build_http_gateway_app(svc)
    client = TestClient(app)
    zbytes = _make_zip("studio-fox")
    sha = hashlib.sha256(zbytes).hexdigest()

    # 1. 回环 CORS preflight
    opt = client.options("/arena/skin_packs/upload", headers={"Origin": "http://127.0.0.1:8810"})
    assert opt.status_code == 204
    assert opt.headers.get("access-control-allow-origin") == "http://127.0.0.1:8810"

    # 2. 缺防 CSRF 头被拒绝
    bad = client.post("/arena/skin_packs/upload", content=zbytes)
    assert bad.status_code == 403

    # 3. 本地上传导入成功
    hdr = {"Origin": "http://127.0.0.1:8810", "X-Requested-With": "BattlePanel-V2", "Content-Type": "application/zip"}
    up = client.post("/arena/skin_packs/upload", content=zbytes, headers=hdr)
    assert up.status_code == 200
    assert up.json()["pack"]["id"] == "studio-fox"
    assert (tmp_path / "skin_packs" / "studio-fox.zip").is_file()

    # 4. 卸载成功
    un = client.post("/arena/skin_packs/uninstall", json={"pack_id": "studio-fox"}, headers=hdr)
    assert un.status_code == 200 and un.json()["removed"] is True
    assert not (tmp_path / "skin_packs" / "studio-fox.zip").exists()

    # 5. 在线一键安装（mock 下载）
    import tools.agent_arena.skin_packs_api as sp_api
    monkeypatch.setattr(sp_api, "_download_first_bytes", lambda urls, **kw: (zbytes, urls[0]))
    ins = client.post(
        "/arena/skin_packs/install",
        json={"pack_id": "studio-fox", "download_url": "https://example.com/studio-fox.zip", "sha256": sha},
        headers=hdr,
    )
    assert ins.status_code == 200
    assert (tmp_path / "skin_packs" / "studio-fox.zip").is_file()
