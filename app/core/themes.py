"""作战面板 v2 · 主题包多源发现、受控静态路由与 .zip 压缩包导入引擎。"""
from __future__ import annotations

import importlib.util
import logging
import mimetypes
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi.responses import FileResponse

from app.core import paths

logger = logging.getLogger(__name__)

THEME_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
BUILTIN_ORDER = {"dark": 0, "light": 1, "eyecare": 2}
BUILTIN_IDS = frozenset(BUILTIN_ORDER.keys())

_ALLOWED_ROOT_ASSETS = frozenset({
    "theme.json", "tokens.css", "fx.js", "kline.js",
    "preview.svg", "preview.png", "preview.webp", "preview.jpg",
})
_ALLOWED_ASSET_EXTS = frozenset({".css", ".js", ".mjs", ".svg", ".png", ".webp", ".jpg", ".woff2", ".json"})
_VALIDATOR_MOD: Any = None


def _get_validator() -> Any:
    global _VALIDATOR_MOD
    if _VALIDATOR_MOD is not None:
        return _VALIDATOR_MOD
    script = paths.THEMES_DIR / "tools" / "validate_theme.py"
    spec = importlib.util.spec_from_file_location("_panel_v2_validate_theme", str(script))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载主题体检模块: {script}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _VALIDATOR_MOD = mod
    return mod


def resolve_user_themes_dir(out_dir: Path | None = None) -> Path:
    if out_dir is not None:
        return Path(out_dir) / "themes"
    env_out = os.environ.get("PANEL_V2_OUT_DIR")
    return (Path(env_out).expanduser().resolve() if env_out else paths.OUT_DIR) / "themes"


def _iter_env_theme_dirs() -> list[Path]:
    raw = os.environ.get("PANEL_V2_THEMES_DIR", "").strip()
    if not raw:
        return []
    return [p for seg in raw.split(os.pathsep) if (s := seg.strip()) and (p := Path(s).expanduser().resolve()).is_dir()]


def _asset_mtime(p: Path) -> int:
    try:
        return int(p.stat().st_mtime)
    except OSError:
        return 0


def _build_swatches(manifest: dict[str, Any], base: str, validator: Any) -> list[str]:
    if isinstance(raw_sw := manifest.get("swatches"), list) and len(raw_sw) >= 3:
        return [str(c) for c in raw_sw[:5]]
    colors = manifest.get("colors") if isinstance(manifest.get("colors"), dict) else None
    derived = validator.derive_tokens_from_colors(base, colors)
    return [derived[k] for k in ("--bg", "--card", "--accent", "--up", "--down")]


def _scan_dir(
    root_dir: Path, source: str, *, validator: Any,
    discovered: dict[str, tuple[dict[str, Any], Path]], invalid: list[dict[str, Any]],
) -> None:
    if not root_dir.is_dir():
        return
    for pdir in sorted(root_dir.iterdir(), key=lambda p: p.name):
        if not pdir.is_dir() or pdir.name.startswith(("_", ".")) or not (pdir / "theme.json").is_file():
            continue
        rep = validator.validate_pack_dir(
            pdir, allow_builtin_id=(source in ("legacy", "repo", "env")),
            is_template=False, strict=False, check_node=False,
        )
        if not rep.get("ok"):
            invalid.append({"dir": pdir.name, "source": source, "errors": list(rep.get("errors") or []), "warnings": list(rep.get("warnings") or [])})
            continue
        manifest, pid = rep["manifest"], str(rep["id"])
        if source == "user" and pid in BUILTIN_IDS:
            invalid.append({"dir": pdir.name, "source": source, "errors": [f"[BUILTIN_PROTECT] 用户目录禁止覆盖内置主题 {pid}"], "warnings": []})
            continue

        base = "light" if str(manifest.get("base") or "").lower() == "light" else "dark"
        is_builtin = bool(manifest.get("builtin", pid in BUILTIN_IDS)) and pid in BUILTIN_IDS
        scripts = manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}
        item: dict[str, Any] = {
            "id": pid, "name": str(manifest.get("name") or pid), "base": base,
            "builtin": is_builtin, "source": source, "removable": (source == "user" and not is_builtin),
            "preset": manifest.get("preset") or ("silk" if base == "light" else "obsidian"),
            "author": str(manifest.get("author") or "community"), "version": str(manifest.get("version") or "1.0.0"),
            "badge": str(manifest.get("badge") or ("本地导入" if source == "user" else ("社区主题" if not is_builtin else ""))),
            "fxLabel": str(manifest.get("fxLabel") or ""), "description": str(manifest.get("description") or ""),
            "swatches": _build_swatches(manifest, base, validator),
            "colors": manifest.get("colors") if isinstance(manifest.get("colors"), dict) else None,
            "ui": manifest.get("ui") if isinstance(manifest.get("ui"), dict) else {},
            "motion": manifest.get("motion") if isinstance(manifest.get("motion"), dict) else {},
            "kline": manifest.get("kline") if isinstance(manifest.get("kline"), dict) else {},
            "warnings": list(rep.get("warnings") or []), "hasCustomJs": False,
        }
        if (tokens_p := pdir / "tokens.css").is_file():
            item["tokensUrl"] = f"/themes/{pid}/tokens.css?v={_asset_mtime(tokens_p)}"
        if (fx_p := pdir / "fx.js").is_file() and scripts.get("fx"):
            item["fxUrl"], item["hasCustomJs"] = f"/themes/{pid}/fx.js?v={_asset_mtime(fx_p)}", True
        if (kl_p := pdir / "kline.js").is_file() and scripts.get("kline"):
            item["klineFxUrl"], item["hasCustomJs"] = f"/themes/{pid}/kline.js?v={_asset_mtime(kl_p)}", True
        discovered[pid] = (item, pdir.resolve())


def discover_theme_packs(
    wdir: Path, *, themes_dir: Path | None = None, out_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Path]]:
    validator = _get_validator()
    tdir = Path(themes_dir) if themes_dir is not None else paths.THEMES_DIR
    discovered: dict[str, tuple[dict[str, Any], Path]] = {}
    invalid: list[dict[str, Any]] = []
    for root, src in (
        (wdir / "themes" / "packs", "legacy"),
        (tdir / "packs", "repo"),
        (resolve_user_themes_dir(out_dir), "user"),
        *((d, "env") for d in _iter_env_theme_dirs()),
    ):
        _scan_dir(root, src, validator=validator, discovered=discovered, invalid=invalid)

    invalid = [it for it in invalid if not (it.get("source") == "legacy" and it.get("dir") in discovered)]
    items = sorted((pair[0] for pair in discovered.values()), key=lambda x: (BUILTIN_ORDER.get(x["id"], 99), x["id"]))
    return items, invalid, {pid: pair[1] for pid, pair in discovered.items()}


def resolve_theme_asset_response(
    pack_id: str, asset_path: str, wdir: Path, *, themes_dir: Path | None = None, out_dir: Path | None = None,
) -> FileResponse | None:
    pid = str(pack_id or "").strip().lower()
    rel = str(asset_path or "").replace("\\", "/").lstrip("/")
    if not THEME_SLUG_RE.match(pid) or not rel or ".." in Path(rel).parts:
        return None
    if "/" not in rel:
        if rel not in _ALLOWED_ROOT_ASSETS:
            return None
    elif not rel.startswith("assets/") or Path(rel).suffix.lower() not in _ALLOWED_ASSET_EXTS:
        return None

    _, _, dir_map = discover_theme_packs(wdir, themes_dir=themes_dir, out_dir=out_dir)
    pack_root = dir_map.get(pid)
    if pack_root is None or (raw_target := pack_root / rel).is_symlink():
        return None
    target = raw_target.resolve()
    if (pack_root not in target.parents and target != pack_root) or not target.is_file():
        return None

    suf = target.suffix.lower()
    media_type = (
        "text/javascript; charset=utf-8" if suf in (".js", ".mjs")
        else ("text/css; charset=utf-8" if suf == ".css" else (mimetypes.guess_type(target.name)[0] or "application/octet-stream"))
    )
    return FileResponse(target, media_type=media_type, headers={"Cache-Control": "no-cache, must-revalidate"})


def import_theme_zip(
    raw_bytes: bytes, wdir: Path, *, allow_js: bool = False,
    themes_dir: Path | None = None, out_dir: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    validator = _get_validator()
    with tempfile.TemporaryDirectory(prefix="panel_theme_imp_") as tmp:
        tmp_path = Path(tmp)
        pack_src, zerrs = validator.extract_zip_safely(raw_bytes, tmp_path)
        if zerrs or pack_src is None:
            return 400, {"ok": False, "detail": "；".join(zerrs) if zerrs else "压缩包解析失败", "errors": zerrs}
        rep = validator.validate_pack_dir(
            pack_src, allow_builtin_id=False, is_template=(pack_src.resolve() == tmp_path.resolve()),
            strict=False, check_node=True,
        )
        if not rep.get("ok"):
            errs = list(rep.get("errors") or [])
            return 400, {"ok": False, "detail": "主题包体检未通过：" + "；".join(errs[:3]), "errors": errs, "warnings": list(rep.get("warnings") or [])}

        pid, name = str(rep["id"]), str(rep["manifest"].get("name") or rep["id"])
        if rep.get("has_js") and not allow_js:
            js_files = list(rep.get("js_files") or [])
            return 200, {
                "ok": False, "needs_js_confirm": True, "id": pid, "name": name, "files": js_files,
                "detail": f"主题「{name}」包含自定义交互脚本（{', '.join(js_files)}），确认信任来源后点击确定导入。",
            }

        user_root = resolve_user_themes_dir(out_dir)
        user_root.mkdir(parents=True, exist_ok=True)
        dest = (user_root / pid).resolve()
        if user_root.resolve() not in dest.parents:
            return 400, {"ok": False, "detail": "目标主题路径非法", "errors": ["[PATH_ESCAPE]"]}

        staging = user_root / f".staging_{pid}_{os.getpid()}"
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(pack_src, staging)
        if dest.exists():
            shutil.rmtree(dest)
        os.replace(staging, dest)

    items, _, _ = discover_theme_packs(wdir, themes_dir=themes_dir, out_dir=out_dir)
    installed = next((it for it in items if it["id"] == pid), None)
    return 200, {"ok": True, "theme": installed, "warnings": list(rep.get("warnings") or []), "detail": f"已导入并就绪主题「{name}」"}


def remove_user_theme(pack_id: str, *, out_dir: Path | None = None) -> tuple[int, dict[str, Any]]:
    pid = str(pack_id or "").strip().lower()
    if not THEME_SLUG_RE.match(pid):
        return 400, {"ok": False, "detail": f"非法主题 ID: {pack_id}"}
    if pid in BUILTIN_IDS:
        return 403, {"ok": False, "detail": f"内置主题「{pid}」受系统保护，不可删除"}
    user_root = resolve_user_themes_dir(out_dir).resolve()
    target = (user_root / pid).resolve()
    if user_root not in target.parents or not target.is_dir():
        return 404, {"ok": False, "detail": f"未找到可移除的本地导入主题「{pid}」"}
    shutil.rmtree(target)
    return 200, {"ok": True, "id": pid, "detail": f"已移除主题「{pid}」"}
