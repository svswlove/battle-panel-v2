# -*- coding: utf-8 -*-
"""tools/agent_arena/skin_packs_api.py · :8819 伴侣网关皮肤扩展包管理端点（在线下载/本地导入/卸载，源码开发模式兜底）。"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import inspect
from pathlib import Path
import re
import shutil
from typing import Any
from urllib.parse import urlparse
from urllib.request import getproxies
import zipfile

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

_MAX_ZIP_BYTES = 32 * 1024 * 1024
_MAX_UNZIP_BYTES = 128 * 1024 * 1024
_MAX_CATALOG_BYTES = 512 * 1024
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_LOOPBACK_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?$", re.IGNORECASE)
_ALLOWED_EXTS = frozenset({".json", ".webp", ".png", ".svg", ".md", ".txt"})
_IMG_EXTS = frozenset({".webp", ".png", ".svg"})
_VALID_POSES = frozenset({
    "idle", "blink", "sit", "run", "grab", "dizzy", "think", "read",
    "search", "happy", "proud", "pat", "sleep", "edge_l", "peek_l", "edge_r", "peek_r", "avatar",
})
_RETIRED_MIRROR_HOSTS = frozenset({"ghfast.top"})
_GITHUB_MIRROR_PREFIXES: tuple[str, ...] = (
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
)
DEFAULT_SKIN_CATALOG_URLS: tuple[str, ...] = (
    "https://gh-proxy.com/https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/catalog.json",
    "https://ghproxy.net/https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/catalog.json",
    "https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/catalog.json",
)


def is_allowed_download_url(raw: str) -> bool:
    u = urlparse(str(raw or "").strip())
    host = (u.hostname or "").lower()
    if not host or host in _RETIRED_MIRROR_HOSTS or host.startswith("169.254."):
        return False
    if u.scheme == "https":
        return True
    if u.scheme == "http" and host in {"127.0.0.1", "localhost"}:
        return True
    return False


def catalog_urls() -> list[str]:
    env = os.environ.get("BATTLEPANEL_SKIN_CATALOG_URL", "").strip()
    if env:
        out = [p.strip() for p in env.split(",") if p.strip() and is_allowed_download_url(p.strip())]
        if out:
            return out
    return list(DEFAULT_SKIN_CATALOG_URLS)


def build_download_candidates(primary: str, mirrors: list[str] | None = None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []

    def _add(u: str) -> None:
        s = str(u or "").strip()
        if s and s not in seen and is_allowed_download_url(s):
            seen.add(s)
            out.append(s)

    for m in (mirrors or []):
        _add(m)
    p = str(primary or "").strip()
    if p.lower().startswith("https://github.com/") and is_allowed_download_url(p):
        for pfx in _GITHUB_MIRROR_PREFIXES:
            _add(pfx + p)
    _add(p)
    return out


def sanitize_catalog_packs(packs: list[Any]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for item in (packs or []):
        if not isinstance(item, dict):
            continue
        raw_dl = str(item.get("download_url") or "").strip()
        dl = raw_dl if is_allowed_download_url(raw_dl) else ""
        raw_m = item.get("mirrors") if isinstance(item.get("mirrors"), list) else []
        mirrors = [u for u in build_download_candidates(dl, [str(x) for x in raw_m]) if u != dl]
        cleaned.append({**item, "download_url": dl, "mirrors": mirrors})
    return cleaned


def validate_skin_pack_zip_bytes(data: bytes) -> dict[str, Any]:
    if not data:
        raise ValueError("压缩包为空")
    if len(data) > _MAX_ZIP_BYTES:
        raise ValueError(f"皮肤包超过体积上限 ({_MAX_ZIP_BYTES // (1024 * 1024)} MB)")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"无效的 zip 文件: {exc}") from exc

    with zf:
        mf_info = None
        mf_prefix = ""
        total_uncompressed = 0
        for info in zf.infolist():
            norm = info.filename.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            if not norm or norm.startswith("/"):
                raise ValueError(f"检测到非法绝对路径: {info.filename}")
            parts = norm.split("/")
            if any(seg == ".." for seg in parts):
                raise ValueError(f"检测到压缩包路径穿越: {info.filename}")
            if info.is_dir():
                continue
            ext = Path(norm).suffix.lower()
            if ext not in _ALLOWED_EXTS:
                raise ValueError(f"皮肤包包含不支持的文件类型: {norm}")
            with zf.open(info, "r") as zf_member:
                while chunk := zf_member.read(65536):
                    total_uncompressed += len(chunk)
                    if total_uncompressed > _MAX_UNZIP_BYTES:
                        raise ValueError("皮肤包解压体积超过 128MB 安全上限")
            if Path(norm).name.lower() == "skin_pack.json" and len(parts) <= 2:
                mf_info = info
                mf_prefix = (parts[0] + "/") if len(parts) == 2 else ""

        if mf_info is None:
            raise ValueError("皮肤包缺少 skin_pack.json 清单文件")
        try:
            mf = json.loads(zf.read(mf_info).decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"skin_pack.json 解析失败: {exc}") from exc
        if not isinstance(mf, dict):
            raise ValueError("skin_pack.json 根对象必须为 JSON 字典")
        pack_id = str(mf.get("id") or "").strip().lower()
        if not _SLUG_RE.fullmatch(pack_id):
            raise ValueError(f"skin_pack.json 中的 id 非法: {mf.get('id')!r}")

        poses_by_skin: dict[str, set[str]] = {}
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            while norm.startswith("./"):
                norm = norm[2:]
            if mf_prefix:
                if not norm.startswith(mf_prefix):
                    continue
                norm = norm[len(mf_prefix):]
            parts = norm.split("/")
            if len(parts) != 2:
                continue
            sid = parts[0].lower()
            p_path = Path(parts[1])
            pose = p_path.stem.lower()
            if _SLUG_RE.fullmatch(sid) and p_path.suffix.lower() in _IMG_EXTS and pose in _VALID_POSES:
                poses_by_skin.setdefault(sid, set()).add(pose)

        valid_skins = 0
        for raw in (mf.get("skins") or []):
            if isinstance(raw, dict):
                sid = str(raw.get("id") or "").strip().lower()
                if _SLUG_RE.fullmatch(sid) and poses_by_skin.get(sid):
                    valid_skins += 1
        if valid_skins == 0:
            raise ValueError("皮肤包内未找到有效的皮肤目录与姿势素材（至少需要 1 个角色及 idle 等素材）")

    return {
        "id": pack_id,
        "name": str(mf.get("name") or pack_id).strip()[:48],
        "version": str(mf.get("version") or "1.0.0").strip()[:24],
        "author": str(mf.get("author") or "").strip()[:64],
        "license": str(mf.get("license") or "").strip()[:80],
        "skin_count": valid_skins,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def save_validated_skin_pack_zip(
    packs_dir: Path,
    data: bytes,
    *,
    expected_id: str = "",
    expected_sha: str = "",
) -> dict[str, Any]:
    meta = validate_skin_pack_zip_bytes(data)
    if expected_id and meta["id"].lower() != expected_id.lower():
        raise ValueError(f"皮肤包 ID 不匹配（期望 {expected_id}，包内为 {meta['id']}）")
    if expected_sha and meta["sha256"].lower() != expected_sha.strip().lower():
        raise ValueError(f"皮肤包 SHA256 校验失败（期望 {expected_sha}，实际 {meta['sha256']}）")
    packs_dir.mkdir(parents=True, exist_ok=True)
    dst = packs_dir / f"{meta['id']}.zip"
    tmp = packs_dir / f"{meta['id']}.zip.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, dst)
    return meta


_HTTPX_HAS_PROXY_KW = "proxy" in inspect.signature(httpx.Client.__init__).parameters


def _detect_system_proxy_url() -> str:
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        if val := str(os.environ.get(key) or "").strip():
            return val if "://" in val else f"http://{val}"
    try:
        sys_p = getproxies() or {}
    except Exception:  # noqa: BLE001
        sys_p = {}
    raw = str(sys_p.get("https") or sys_p.get("http") or "").strip()
    if not raw:
        return ""
    return raw if "://" in raw else f"http://{raw}"


def _is_loopback_target(raw_url: str) -> bool:
    host = (urlparse(str(raw_url or "")).hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"} or host.startswith("127.")


def _download_first_bytes(urls: list[str], *, max_bytes: int, timeout: float) -> tuple[bytes, str]:
    if not urls:
        raise RuntimeError("未配置可用下载地址")
    sys_proxy = "" if all(_is_loopback_target(u) for u in urls) else _detect_system_proxy_url()
    proxy_modes: list[str] = [sys_proxy, ""] if sys_proxy else [""]
    connect_t = min(5.0, max(1.0, float(timeout)))
    t_cfg = httpx.Timeout(timeout, connect=connect_t)
    errs: list[str] = []
    for p_url in proxy_modes:
        kw: dict[str, Any] = {"timeout": t_cfg, "follow_redirects": True, "trust_env": False}
        if p_url:
            kw["proxy" if _HTTPX_HAS_PROXY_KW else "proxies"] = p_url
        with httpx.Client(**kw) as client:
            for u in urls:
                if p_url and _is_loopback_target(u):
                    continue
                try:
                    resp = client.get(
                        u,
                        headers={"User-Agent": "BattlePanel-Gateway/2.0", "Cache-Control": "no-cache"},
                    )
                    if resp.status_code != 200:
                        errs.append(f"{u} → HTTP {resp.status_code}")
                        continue
                    raw = resp.content
                    if len(raw) > max_bytes:
                        errs.append(f"{u} → 文件超过大小上限")
                        continue
                    if raw:
                        return raw, u
                except Exception as exc:  # noqa: BLE001
                    errs.append(f"{u} → {exc}")
    raise RuntimeError("；".join(errs[-4:]) if errs else "所有下载线路均不可达")


def _cors_headers(request: Request) -> dict[str, str]:
    origin = str(request.headers.get("origin") or "").strip()
    if origin and _LOOPBACK_ORIGIN_RE.fullmatch(origin):
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type, X-Requested-With",
            "Vary": "Origin",
        }
    return {}


def _json_resp(request: Request, payload: dict[str, Any], status_code: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status_code, headers=_cors_headers(request))


def _check_mutation_guard(request: Request) -> JSONResponse | None:
    origin = str(request.headers.get("origin") or "").strip()
    if origin and not _LOOPBACK_ORIGIN_RE.fullmatch(origin):
        return _json_resp(request, {"ok": False, "error": "forbidden origin"}, 403)
    if str(request.headers.get("x-requested-with") or "").strip() != "BattlePanel-V2":
        return _json_resp(request, {"ok": False, "error": "missing panel request guard header"}, 403)
    return None


def make_skin_pack_handlers(service: Any):
    packs_dir = Path(service.storage.base_dir) / "skin_packs"

    async def handle_options(request: Request) -> Response:
        return Response(status_code=204, headers=_cors_headers(request))

    async def handle_catalog(request: Request) -> Response:
        if request.method == "OPTIONS":
            return await handle_options(request)
        try:
            raw, src = await asyncio.to_thread(
                _download_first_bytes, catalog_urls(), max_bytes=_MAX_CATALOG_BYTES, timeout=12.0,
            )
            doc = json.loads(raw.decode("utf-8"))
            raw_packs = doc.get("packs") if isinstance(doc, dict) and isinstance(doc.get("packs"), list) else []
            packs = sanitize_catalog_packs(raw_packs)
            return _json_resp(request, {
                "ok": True,
                "mode": "gateway",
                "source_url": src,
                "updated_at": doc.get("updated_at") if isinstance(doc, dict) else "",
                "packs": packs,
            })
        except Exception as exc:  # noqa: BLE001
            return _json_resp(request, {
                "ok": True,
                "mode": "gateway",
                "packs": [],
                "remote_error": f"在线扩展包目录暂不可达（{exc}），可直接使用下方本地 .zip 导入",
            })

    async def handle_install(request: Request) -> Response:
        if request.method == "OPTIONS":
            return await handle_options(request)
        if err := _check_mutation_guard(request):
            return err
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _json_resp(request, {"ok": False, "error": "无效的请求参数"}, 400)
        if not isinstance(body, dict):
            return _json_resp(request, {"ok": False, "error": "无效的请求参数"}, 400)
        pack_id = str(body.get("pack_id") or "").strip().lower()
        if pack_id and not _SLUG_RE.fullmatch(pack_id):
            return _json_resp(request, {"ok": False, "error": "非法 pack_id"}, 400)
        mirrors = body.get("mirrors") if isinstance(body.get("mirrors"), list) else []
        cands = build_download_candidates(str(body.get("download_url") or ""), [str(x) for x in mirrors])
        if not cands:
            return _json_resp(request, {"ok": False, "error": "缺少合法的 HTTPS 下载地址"}, 400)
        try:
            raw, src = await asyncio.to_thread(
                _download_first_bytes, cands, max_bytes=_MAX_ZIP_BYTES, timeout=90.0,
            )
        except Exception as exc:  # noqa: BLE001
            return _json_resp(request, {"ok": False, "error": f"下载皮肤包失败: {exc}"}, 502)
        try:
            meta = save_validated_skin_pack_zip(
                packs_dir, raw, expected_id=pack_id, expected_sha=str(body.get("sha256") or ""),
            )
            return _json_resp(request, {"ok": True, "mode": "gateway", "source_url": src, "pack": meta})
        except ValueError as exc:
            return _json_resp(request, {"ok": False, "error": str(exc)}, 400)

    async def _read_bounded(request: Request) -> bytes:
        cl_raw = str(request.headers.get("content-length") or "").strip()
        if cl_raw.isdigit() and int(cl_raw) > _MAX_ZIP_BYTES:
            raise ValueError(f"皮肤包超过体积上限 ({_MAX_ZIP_BYTES // (1024 * 1024)} MB)")
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > _MAX_ZIP_BYTES:
                raise ValueError(f"皮肤包超过体积上限 ({_MAX_ZIP_BYTES // (1024 * 1024)} MB)")
            chunks.append(chunk)
        return b"".join(chunks)

    async def handle_upload(request: Request) -> Response:
        if request.method == "OPTIONS":
            return await handle_options(request)
        if err := _check_mutation_guard(request):
            return err
        expected_id = str(request.query_params.get("pack_id") or "").strip().lower()
        if expected_id and not _SLUG_RE.fullmatch(expected_id):
            return _json_resp(request, {"ok": False, "error": "非法 pack_id"}, 400)
        expected_sha = str(request.query_params.get("sha256") or "").strip().lower()
        try:
            raw = await _read_bounded(request)
            meta = save_validated_skin_pack_zip(
                packs_dir, raw, expected_id=expected_id, expected_sha=expected_sha,
            )
            return _json_resp(request, {"ok": True, "mode": "gateway", "pack": meta})
        except ValueError as exc:
            return _json_resp(request, {"ok": False, "error": str(exc)}, 400)

    async def handle_uninstall(request: Request) -> Response:
        if request.method == "OPTIONS":
            return await handle_options(request)
        if err := _check_mutation_guard(request):
            return err
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return _json_resp(request, {"ok": False, "error": "无效的请求参数"}, 400)
        pack_id = str((body or {}).get("pack_id") or "").strip().lower() if isinstance(body, dict) else ""
        if not _SLUG_RE.fullmatch(pack_id):
            return _json_resp(request, {"ok": False, "error": "非法 pack_id"}, 400)
        removed = False
        zp = packs_dir / f"{pack_id}.zip"
        if zp.is_file():
            zp.unlink()
            removed = True
        fp = packs_dir / pack_id
        if fp.is_dir() and (fp / "skin_pack.json").is_file():
            shutil.rmtree(fp)
            removed = True
        return _json_resp(request, {"ok": True, "pack_id": pack_id, "removed": removed})

    return handle_catalog, handle_install, handle_upload, handle_uninstall


def register_skin_pack_mcp_routes(mcp: Any, service: Any) -> None:
    cat_fn, ins_fn, up_fn, un_fn = make_skin_pack_handlers(service)
    mcp.custom_route("/arena/skin_packs/catalog", methods=["GET", "OPTIONS"])(cat_fn)
    mcp.custom_route("/arena/skin_packs/install", methods=["POST", "OPTIONS"])(ins_fn)
    mcp.custom_route("/arena/skin_packs/upload", methods=["POST", "OPTIONS"])(up_fn)
    mcp.custom_route("/arena/skin_packs/uninstall", methods=["POST", "OPTIONS"])(un_fn)


def skin_pack_starlette_routes(service: Any) -> list[Route]:
    cat_fn, ins_fn, up_fn, un_fn = make_skin_pack_handlers(service)
    return [
        Route("/arena/skin_packs/catalog", cat_fn, methods=["GET", "OPTIONS"]),
        Route("/arena/skin_packs/install", ins_fn, methods=["POST", "OPTIONS"]),
        Route("/arena/skin_packs/upload", up_fn, methods=["POST", "OPTIONS"]),
        Route("/arena/skin_packs/uninstall", un_fn, methods=["POST", "OPTIONS"]),
    ]
