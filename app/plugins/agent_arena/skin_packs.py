# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/skin_packs.py · 可插拔桌宠皮肤扩展包加载器（纯只读，支持目录与单文件 .zip）。"""
from __future__ import annotations

import contextlib
import hashlib
import json
import re
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Response

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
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


def _scan_zip_pack(zpath: Path) -> dict[str, Any] | None:
    try:
        with zipfile.ZipFile(zpath, "r") as zf:
            names = set(zf.namelist())
            if "skin_pack.json" not in names:
                return None
            doc = json.loads(zf.read("skin_pack.json").decode("utf-8"))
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
    for nm in names:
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
                if base in fp.parents and fp.is_file():
                    raw_bytes, mime = fp.read_bytes(), mt
                    break
            if raw_bytes is not None:
                break
    else:
        with zipfile.ZipFile(Path(src_path_s), "r") as zf:
            names = set(zf.namelist())
            for cp in cand_poses:
                for ext, mt in _EXT_MIME:
                    member = f"{sid}/{cp}{ext}"
                    if member in names:
                        raw_bytes, mime = zf.read(member), mt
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


def register_skin_pack_routes(router: APIRouter, store: Any) -> None:
    @router.get("/skin_packs")
    def get_skin_packs() -> dict[str, Any]:
        return public_skin_packs_summary(store)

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
            headers={"Cache-Control": "public, max-age=86400", "ETag": etag},
        )
