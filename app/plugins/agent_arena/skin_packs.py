# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/skin_packs.py · 可插拔桌宠皮肤扩展包加载与本地安全导入/卸载（支持目录与单文件 .zip）。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_LOOPBACK_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::\d{1,5})?$", re.IGNORECASE)
_MAX_ZIP_BYTES = 32 * 1024 * 1024
_MAX_UNZIP_BYTES = 128 * 1024 * 1024
_MAX_SINGLE_ASSET_BYTES = 8 * 1024 * 1024
_ALLOWED_ZIP_EXTS: frozenset[str] = frozenset({".json", ".webp", ".png", ".svg", ".md", ".txt"})
_VALID_POSES: frozenset[str] = frozenset({
    "idle", "blink", "sit", "run", "grab", "dizzy", "think", "read",
    "search", "happy", "proud", "pat", "sleep", "edge_l", "peek_l", "edge_r", "peek_r", "avatar",
})
_EXT_MIME: tuple[tuple[str, str], ...] = (
    (".webp", "image/webp"),
    (".png", "image/png"),
    (".svg", "image/svg+xml"),
)
_CACHE_LOCK = threading.Lock()
_MANIFEST_CACHE: dict[str, tuple[float, tuple[Any, ...], dict[str, Any]]] = {}
_ASSET_CACHE: dict[tuple[str, str, str, str], tuple[bytes, str, str]] = {}
_ASSET_CACHE_MAX = 256
_MANIFEST_TTL_S = 4.0


def skin_packs_dir(store: Any) -> Path:
    return Path(store.base_dir) / "skin_packs"


def _valid_slug(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not _SLUG_RE.fullmatch(val):
        raise ValueError(f"非法标识: {raw!r}")
    return val


def _dir_signature(root: Path) -> tuple[Any, ...]:
    if not root.is_dir():
        return ()
    items: list[tuple[str, int, int]] = []
    with contextlib.suppress(OSError):
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_file() and entry.suffix.lower() == ".zip":
                st = entry.stat()
                items.append((entry.name, int(st.st_mtime_ns), int(st.st_size)))
            elif entry.is_dir() and (mf := entry / "skin_pack.json").is_file():
                st = mf.stat()
                items.append((entry.name, int(st.st_mtime_ns), int(st.st_size)))
    return tuple(items)


def _normalize_skin_entry(raw: Any, *, pack_id: str, pack_ver: str, available_poses: set[str]) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    try:
        sid = _valid_slug(raw.get("id"))
    except ValueError:
        return None
    if "idle" not in available_poses and not available_poses:
        return None
    poses = sorted(p for p in available_poses if p in _VALID_POSES)
    return {
        "id": sid,
        "pack_id": pack_id,
        "pack_version": pack_ver,
        "label": str(raw.get("label") or sid)[:32],
        "model": str(raw.get("model") or "")[:32],
        "badge": str(raw.get("badge") or "")[:40],
        "default_color": str(raw.get("default_color") or "")[:24],
        "voice_lines": [str(x)[:120] for x in (raw.get("voice_lines") or []) if isinstance(x, str) and x.strip()][:8],
        "poses": poses,
        "base_url": f"/api/p/agent_arena/skin_packs/{pack_id}/{sid}",
    }


def _scan_dir_pack(pdir: Path) -> dict[str, Any] | None:
    mf_path = pdir / "skin_pack.json"
    if not mf_path.is_file():
        return None
    try:
        doc = json.loads(mf_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    try:
        pack_id = _valid_slug(doc.get("id") or pdir.name)
    except ValueError:
        return None
    pack_ver = str(doc.get("version") or "1.0.0")[:24]
    skins: list[dict[str, Any]] = []
    for raw_s in (doc.get("skins") or []):
        if not isinstance(raw_s, dict):
            continue
        sid = str(raw_s.get("id") or "").strip().lower()
        sdir = pdir / sid if sid and _SLUG_RE.fullmatch(sid) else None
        poses: set[str] = set()
        if sdir is not None and sdir.is_dir():
            for ext, _ in _EXT_MIME:
                for p in sdir.glob(f"*{ext}"):
                    if p.stem.lower() in _VALID_POSES:
                        poses.add(p.stem.lower())
        if norm := _normalize_skin_entry(raw_s, pack_id=pack_id, pack_ver=pack_ver, available_poses=poses):
            skins.append(norm)
    if not skins:
        return None
    return {
        "id": pack_id,
        "name": str(doc.get("name") or pack_id)[:48],
        "version": pack_ver,
        "author": str(doc.get("author") or "")[:64],
        "license": str(doc.get("license") or "")[:80],
        "description": str(doc.get("description") or "")[:180],
        "source_kind": "dir",
        "source_path": str(pdir),
        "skins": skins,
    }


def _norm_zip_member(raw_name: str) -> str:
    norm = str(raw_name or "").replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def _locate_zip_manifest(zf: zipfile.ZipFile) -> tuple[zipfile.ZipInfo | None, str]:
    root_hit: zipfile.ZipInfo | None = None
    sub_hit: tuple[zipfile.ZipInfo, str] | None = None
    for info in zf.infolist():
        if info.is_dir():
            continue
        norm = _norm_zip_member(info.filename)
        parts = [p for p in norm.split("/") if p]
        if len(parts) == 1 and parts[0].lower() == "skin_pack.json":
            root_hit = info
            break
        if len(parts) == 2 and parts[1].lower() == "skin_pack.json" and sub_hit is None:
            sub_hit = (info, parts[0] + "/")
    if root_hit is not None:
        return root_hit, ""
    if sub_hit is not None:
        return sub_hit
    return None, ""


def validate_skin_pack_zip_bytes(data: bytes) -> dict[str, Any]:
    if not data:
        raise ValueError("压缩包为空")
    if len(data) > _MAX_ZIP_BYTES:
        raise ValueError(f"皮肤包超过体积上限 ({_MAX_ZIP_BYTES // (1024 * 1024)} MB)")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"无效的 zip 文件: {exc}") from exc

    img_exts = {ext for ext, _ in _EXT_MIME}
    with zf:
        total_uncompressed = 0
        for info in zf.infolist():
            norm = _norm_zip_member(info.filename)
            if not norm or norm.startswith("/"):
                raise ValueError(f"检测到非法绝对路径: {info.filename}")
            parts = norm.split("/")
            if any(seg == ".." for seg in parts):
                raise ValueError(f"检测到压缩包路径穿越: {info.filename}")
            if info.is_dir():
                continue
            if Path(norm).suffix.lower() not in _ALLOWED_ZIP_EXTS:
                raise ValueError(f"皮肤包包含不支持的文件类型: {norm}")
            with zf.open(info, "r") as zf_member:
                while chunk := zf_member.read(65536):
                    total_uncompressed += len(chunk)
                    if total_uncompressed > _MAX_UNZIP_BYTES:
                        raise ValueError("皮肤包解压体积超过 128MB 安全上限")

        mf_info, mf_prefix = _locate_zip_manifest(zf)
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
            norm = _norm_zip_member(info.filename)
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
            if _SLUG_RE.fullmatch(sid) and p_path.suffix.lower() in img_exts and pose in _VALID_POSES:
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
    if expected_id and meta["id"].lower() != expected_id.strip().lower():
        raise ValueError(f"皮肤包 ID 不匹配（期望 {expected_id}，包内为 {meta['id']}）")
    if expected_sha and meta["sha256"].lower() != expected_sha.strip().lower():
        raise ValueError(f"皮肤包 SHA256 校验失败（期望 {expected_sha}，实际 {meta['sha256']}）")
    packs_dir.mkdir(parents=True, exist_ok=True)
    dst = packs_dir / f"{meta['id']}.zip"
    tmp = packs_dir / f"{meta['id']}.zip.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, dst)
    return meta


def invalidate_skin_pack_cache(store: Any) -> None:
    cache_key = str(skin_packs_dir(store))
    with _CACHE_LOCK:
        _MANIFEST_CACHE.pop(cache_key, None)
        for ak in [k for k in _ASSET_CACHE if k[0] == cache_key]:
            _ASSET_CACHE.pop(ak, None)


def _scan_zip_pack(zpath: Path) -> dict[str, Any] | None:
    try:
        with zipfile.ZipFile(zpath, "r") as zf:
            mf_info, mf_prefix = _locate_zip_manifest(zf)
            if mf_info is None:
                return None
            doc = json.loads(zf.read(mf_info).decode("utf-8"))
            raw_names = [_norm_zip_member(i.filename) for i in zf.infolist() if not i.is_dir()]
    except (OSError, ValueError, zipfile.BadZipFile, KeyError):
        return None
    if not isinstance(doc, dict):
        return None
    try:
        pack_id = _valid_slug(doc.get("id") or zpath.stem)
    except ValueError:
        return None
    pack_ver = str(doc.get("version") or "1.0.0")[:24]
    poses_by_skin: dict[str, set[str]] = {}
    for nm in raw_names:
        if mf_prefix:
            if not nm.startswith(mf_prefix):
                continue
            nm = nm[len(mf_prefix):]
        parts = nm.split("/")
        if len(parts) != 2:
            continue
        sid, fname = parts[0].lower(), parts[1].lower()
        if not _SLUG_RE.fullmatch(sid):
            continue
        for ext, _ in _EXT_MIME:
            if fname.endswith(ext):
                stem = fname[: -len(ext)]
                if stem in _VALID_POSES:
                    poses_by_skin.setdefault(sid, set()).add(stem)
                break
    skins: list[dict[str, Any]] = []
    for raw_s in (doc.get("skins") or []):
        if not isinstance(raw_s, dict):
            continue
        sid = str(raw_s.get("id") or "").strip().lower()
        if norm := _normalize_skin_entry(raw_s, pack_id=pack_id, pack_ver=pack_ver, available_poses=poses_by_skin.get(sid, set())):
            skins.append(norm)
    if not skins:
        return None
    return {
        "id": pack_id,
        "name": str(doc.get("name") or pack_id)[:48],
        "version": pack_ver,
        "author": str(doc.get("author") or "")[:64],
        "license": str(doc.get("license") or "")[:80],
        "description": str(doc.get("description") or "")[:180],
        "source_kind": "zip",
        "source_path": str(zpath),
        "skins": skins,
    }


def list_skin_packs(store: Any) -> dict[str, Any]:
    root = skin_packs_dir(store)
    cache_key = str(root)
    sig = _dir_signature(root)
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _MANIFEST_CACHE.get(cache_key)
        if hit is not None and hit[1] == sig and (now - hit[0]) <= _MANIFEST_TTL_S:
            return hit[2]
        if hit is not None and hit[1] != sig:
            for ak in [k for k in _ASSET_CACHE if k[0] == cache_key]:
                _ASSET_CACHE.pop(ak, None)

    packs: list[dict[str, Any]] = []
    seen_pack_ids: set[str] = set()
    if root.is_dir():
        for entry in sorted(root.iterdir(), key=lambda p: (0 if p.is_dir() else 1, p.name.lower())):
            pk = _scan_dir_pack(entry) if entry.is_dir() else (_scan_zip_pack(entry) if entry.suffix.lower() == ".zip" else None)
            if pk and pk["id"] not in seen_pack_ids:
                seen_pack_ids.add(pk["id"])
                packs.append(pk)

    skins_flat: list[dict[str, Any]] = []
    seen_skins: set[str] = set()
    for pk in packs:
        for sk in pk["skins"]:
            if sk["id"] not in seen_skins:
                seen_skins.add(sk["id"])
                skins_flat.append(sk)

    public_packs = [{k: v for k, v in pk.items() if k != "source_path"} for pk in packs]
    result = {
        "ok": True,
        "writable": True,
        "has_external_packs": bool(skins_flat),
        "pack_count": len(public_packs),
        "skin_count": len(skins_flat),
        "skin_pack_dir": str(root),
        "packs": public_packs,
        "skins": skins_flat,
        "_sources": {pk["id"]: (pk["source_kind"], pk["source_path"], pk["version"]) for pk in packs},
    }
    with _CACHE_LOCK:
        _MANIFEST_CACHE[cache_key] = (now, sig, result)
    return result


def public_skin_packs_summary(store: Any) -> dict[str, Any]:
    raw = list_skin_packs(store)
    return {k: v for k, v in raw.items() if k != "_sources"}


def read_skin_asset(store: Any, pack_id: str, skin_id: str, pose: str) -> tuple[bytes, str, str]:
    pid = _valid_slug(pack_id)
    sid = _valid_slug(skin_id)
    p_clean = str(pose or "").strip().lower()
    for ext, _ in _EXT_MIME:
        if p_clean.endswith(ext):
            p_clean = p_clean[: -len(ext)]
            break
    if p_clean not in _VALID_POSES:
        raise KeyError(f"未知姿势: {pose!r}")

    info = list_skin_packs(store)
    src = (info.get("_sources") or {}).get(pid)
    if not src:
        raise KeyError(f"皮肤扩展包不存在: {pid}")
    src_kind, src_path_s, pack_ver = src
    cache_key = (str(skin_packs_dir(store)), pid, f"{sid}:{pack_ver}", p_clean)
    with _CACHE_LOCK:
        if hit := _ASSET_CACHE.get(cache_key):
            return hit

    cand_poses = [p_clean] if p_clean == "idle" else [p_clean, "idle"]
    raw_bytes: bytes | None = None
    mime = "application/octet-stream"
    if src_kind == "dir":
        base = Path(src_path_s).resolve()
        for cp in cand_poses:
            for ext, mt in _EXT_MIME:
                fp = (base / sid / f"{cp}{ext}").resolve()
                if base in fp.parents and fp.is_file() and fp.stat().st_size <= _MAX_SINGLE_ASSET_BYTES:
                    raw_bytes, mime = fp.read_bytes(), mt
                    break
            if raw_bytes is not None:
                break
    else:
        with zipfile.ZipFile(Path(src_path_s), "r") as zf:
            _, mf_prefix = _locate_zip_manifest(zf)
            by_norm = {_norm_zip_member(i.filename).lower(): i for i in zf.infolist() if not i.is_dir()}
            pfx = mf_prefix.lower()
            for cp in cand_poses:
                for ext, mt in _EXT_MIME:
                    member = f"{pfx}{sid}/{cp}{ext}"
                    if zinfo := by_norm.get(member):
                        with zf.open(zinfo, "r") as zf_member:
                            buf = zf_member.read(_MAX_SINGLE_ASSET_BYTES + 1)
                        if len(buf) <= _MAX_SINGLE_ASSET_BYTES:
                            raw_bytes, mime = buf, mt
                            break
                if raw_bytes is not None:
                    break

    if raw_bytes is None:
        raise KeyError(f"皮肤素材不存在: {pid}/{sid}/{p_clean}")
    etag = f'"{hashlib.sha256(raw_bytes).hexdigest()[:16]}"'
    val = (raw_bytes, mime, etag)
    with _CACHE_LOCK:
        if len(_ASSET_CACHE) >= _ASSET_CACHE_MAX:
            _ASSET_CACHE.clear()
        _ASSET_CACHE[cache_key] = val
    return val


def _check_panel_mutation_guard(request: Request) -> JSONResponse | None:
    origin = str(request.headers.get("origin") or "").strip()
    if origin and not _LOOPBACK_ORIGIN_RE.fullmatch(origin):
        return JSONResponse({"ok": False, "error": "forbidden origin"}, status_code=403)
    if str(request.headers.get("x-requested-with") or "").strip() != "BattlePanel-V2":
        return JSONResponse({"ok": False, "error": "missing panel request guard header"}, status_code=403)
    return None


async def _read_bounded_body(request: Request, limit: int) -> bytes:
    cl_raw = str(request.headers.get("content-length") or "").strip()
    if cl_raw.isdigit() and int(cl_raw) > limit:
        raise ValueError(f"皮肤包超过体积上限 ({limit // (1024 * 1024)} MB)")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise ValueError(f"皮肤包超过体积上限 ({limit // (1024 * 1024)} MB)")
        chunks.append(chunk)
    return b"".join(chunks)


def register_skin_pack_routes(router: APIRouter, store: Any) -> None:
    @router.get("/skin_packs")
    def get_skin_packs() -> dict[str, Any]:
        return public_skin_packs_summary(store)

    @router.post("/skin_packs/upload")
    async def post_skin_pack_upload(
        request: Request,
        pack_id: str = Query(default=""),
        sha256: str = Query(default=""),
    ) -> Response:
        if err := _check_panel_mutation_guard(request):
            return err
        pid_clean = str(pack_id or "").strip().lower()
        if pid_clean and not _SLUG_RE.fullmatch(pid_clean):
            return JSONResponse({"ok": False, "error": "非法 pack_id"}, status_code=400)
        try:
            raw = await _read_bounded_body(request, _MAX_ZIP_BYTES)
            meta = save_validated_skin_pack_zip(
                skin_packs_dir(store), raw, expected_id=pid_clean, expected_sha=str(sha256 or "").strip(),
            )
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
        invalidate_skin_pack_cache(store)
        return JSONResponse({"ok": True, "mode": "panel", "pack": meta})

    @router.post("/skin_packs/uninstall")
    async def post_skin_pack_uninstall(request: Request) -> Response:
        if err := _check_panel_mutation_guard(request):
            return err
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse({"ok": False, "error": "无效的请求参数"}, status_code=400)
        pid = str((body or {}).get("pack_id") or "").strip().lower() if isinstance(body, dict) else ""
        if not _SLUG_RE.fullmatch(pid):
            return JSONResponse({"ok": False, "error": "非法 pack_id"}, status_code=400)
        root = skin_packs_dir(store)
        removed = False
        zp = root / f"{pid}.zip"
        if zp.is_file():
            zp.unlink()
            removed = True
        fp = root / pid
        if fp.is_dir() and (fp / "skin_pack.json").is_file():
            shutil.rmtree(fp)
            removed = True
        invalidate_skin_pack_cache(store)
        return JSONResponse({"ok": True, "mode": "panel", "pack_id": pid, "removed": removed})

    @router.get("/skin_packs/{pack_id}/{skin_id}/{pose}")
    def get_skin_pack_asset(pack_id: str, skin_id: str, pose: str) -> Response:
        try:
            raw, mime, etag = read_skin_asset(store, pack_id, skin_id, pose)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return Response(
            content=raw,
            media_type=mime,
            headers={
                "Cache-Control": "public, max-age=86400",
                "ETag": etag,
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                "X-Content-Type-Options": "nosniff",
            },
        )
