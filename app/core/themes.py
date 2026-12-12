"""作战面板 v2 · 主题包多源发现、受控静态路由与 .zip 压缩包导入引擎。

职责：
  1. 4 源优先级发现（legacy < repo < user < env），零静默吞错（返回 themes + invalid）；
  2. 受控静态路由 `/themes/{pack_id}/{asset_path}`（严守零外部 StaticFiles 挂载与防路径穿越）；
  3. `.zip` / `.paneltheme.zip` 纯二进制导入与安全体检（零 python-multipart 依赖）+ 用户主题卸载。
"""
from __future__ import annotations

import importlib.util
import json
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
    """按需加载 themes/tools/validate_theme.py，确保 CLI / API / 导入共用唯一校验逻辑。"""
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
    """实时解析用户 .zip 导入主题目录（尊重测试期 PANEL_V2_OUT_DIR 环境变量覆盖）。"""
    if out_dir is not None:
        return Path(out_dir) / "themes"
    env_out = os.environ.get("PANEL_V2_OUT_DIR")
    base_out = Path(env_out).expanduser().resolve() if env_out else paths.OUT_DIR
    return base_out / "themes"


def _iter_env_theme_dirs() -> list[Path]:
    raw = os.environ.get("PANEL_V2_THEMES_DIR", "").strip()
    if not raw:
        return []
    out: list[Path] = []
    for seg in raw.split(os.pathsep):
        s = seg.strip()
        if not s:
            continue
        p = Path(s).expanduser().resolve()
        if p.is_dir():
            out.append(p)
    return out


def _asset_mtime(p: Path) -> int:
    try:
        return int(p.stat().st_mtime)
    except OSError:
        return 0


def _build_swatches(manifest: dict[str, Any], base: str, validator: Any) -> list[str]:
    raw_sw = manifest.get("swatches")
    if isinstance(raw_sw, list) and len(raw_sw) >= 3:
        return [str(c) for c in raw_sw[:5]]
    colors = manifest.get("colors") if isinstance(manifest.get("colors"), dict) else None
    derived = validator.derive_tokens_from_colors(base, colors)
    return [
        derived["--bg"],
        derived["--card"],
        derived["--accent"],
        derived["--up"],
        derived["--down"],
    ]


def _scan_dir(
    root_dir: Path,
    source: str,
    *,
    validator: Any,
    discovered: dict[str, tuple[dict[str, Any], Path]],
    invalid: list[dict[str, Any]],
) -> None:
    if not root_dir.is_dir():
        return
    for pdir in sorted(root_dir.iterdir(), key=lambda p: p.name):
        if not pdir.is_dir() or pdir.name.startswith(("_", ".")):
            continue
        meta_path = pdir / "theme.json"
        if not meta_path.is_file():
            continue
        allow_builtin = source in ("legacy", "repo", "env")
        rep = validator.validate_pack_dir(
            pdir,
            allow_builtin_id=allow_builtin,
            is_template=False,
            strict=False,
            check_node=False,
        )
        if not rep.get("ok"):
            invalid.append({
                "dir": pdir.name,
                "source": source,
                "errors": list(rep.get("errors") or []),
                "warnings": list(rep.get("warnings") or []),
            })
            continue
        manifest = rep["manifest"]
        pid = str(rep["id"])
        if source == "user" and pid in BUILTIN_IDS:
            invalid.append({
                "dir": pdir.name,
                "source": source,
                "errors": [f"[BUILTIN_PROTECT] 用户目录禁止覆盖内置主题 {pid}"],
                "warnings": [],
            })
            continue

        base = "light" if str(manifest.get("base") or "").lower() == "light" else "dark"
        is_builtin = bool(manifest.get("builtin", pid in BUILTIN_IDS)) and pid in BUILTIN_IDS
        scripts = manifest.get("scripts") if isinstance(manifest.get("scripts"), dict) else {}
        item: dict[str, Any] = {
            "id": pid,
            "name": str(manifest.get("name") or pid),
            "base": base,
            "builtin": is_builtin,
            "source": source,
            "removable": (source == "user" and not is_builtin),
            "preset": manifest.get("preset") or ("silk" if base == "light" else "obsidian"),
            "author": str(manifest.get("author") or "community"),
            "version": str(manifest.get("version") or "1.0.0"),
            "badge": str(manifest.get("badge") or ("本地导入" if source == "user" else ("社区主题" if not is_builtin else ""))),
            "fxLabel": str(manifest.get("fxLabel") or ""),
            "description": str(manifest.get("description") or ""),
            "swatches": _build_swatches(manifest, base, validator),
            "colors": manifest.get("colors") if isinstance(manifest.get("colors"), dict) else None,
            "ui": manifest.get("ui") if isinstance(manifest.get("ui"), dict) else {},
            "motion": manifest.get("motion") if isinstance(manifest.get("motion"), dict) else {},
            "kline": manifest.get("kline") if isinstance(manifest.get("kline"), dict) else {},
            "warnings": list(rep.get("warnings") or []),
            "hasCustomJs": False,
        }
        tokens_p = pdir / "tokens.css"
        if tokens_p.is_file():
            item["tokensUrl"] = f"/themes/{pid}/tokens.css?v={_asset_mtime(tokens_p)}"
        fx_p = pdir / "fx.js"
        if fx_p.is_file() and scripts.get("fx"):
            item["fxUrl"] = f"/themes/{pid}/fx.js?v={_asset_mtime(fx_p)}"
            item["hasCustomJs"] = True
        kl_p = pdir / "kline.js"
        if kl_p.is_file() and scripts.get("kline"):
            item["klineFxUrl"] = f"/themes/{pid}/kline.js?v={_asset_mtime(kl_p)}"
            item["hasCustomJs"] = True
        discovered[pid] = (item, pdir.resolve())


def discover_theme_packs(
    wdir: Path,
    *,
    themes_dir: Path | None = None,
    out_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Path]]:
    """4 源优先级发现主题包，返回 (themes_list, invalid_list, id_to_dir_map)。"""
    validator = _get_validator()
    tdir = Path(themes_dir) if themes_dir is not None else paths.THEMES_DIR
    discovered: dict[str, tuple[dict[str, Any], Path]] = {}
    invalid: list[dict[str, Any]] = []

    # 优先级从低到高：legacy < repo < user < env
    _scan_dir(wdir / "themes" / "packs", "legacy", validator=validator, discovered=discovered, invalid=invalid)
    _scan_dir(tdir / "packs", "repo", validator=validator, discovered=discovered, invalid=invalid)
    _scan_dir(resolve_user_themes_dir(out_dir), "user", validator=validator, discovered=discovered, invalid=invalid)
    for env_dir in _iter_env_theme_dirs():
        _scan_dir(env_dir, "env", validator=validator, discovered=discovered, invalid=invalid)

    invalid = [
        it for it in invalid
        if not (it.get("source") == "legacy" and it.get("dir") in discovered)
    ]
    items = [pair[0] for pair in discovered.values()]
    items.sort(key=lambda x: (BUILTIN_ORDER.get(x["id"], 99), x["id"]))
    dir_map = {pid: pair[1] for pid, pair in discovered.items()}
    return items, invalid, dir_map


def resolve_theme_asset_response(
    pack_id: str,
    asset_path: str,
    wdir: Path,
    *,
    themes_dir: Path | None = None,
    out_dir: Path | None = None,
) -> FileResponse | None:
    """受控返回主题包静态资产（严格防目录穿越与符号链接逃逸）。"""
    pid = str(pack_id or "").strip().lower()
    if not THEME_SLUG_RE.match(pid):
        return None
    rel = str(asset_path or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in Path(rel).parts:
        return None
    if "/" not in rel:
        if rel not in _ALLOWED_ROOT_ASSETS:
            return None
    else:
        if not rel.startswith("assets/") or Path(rel).suffix.lower() not in _ALLOWED_ASSET_EXTS:
            return None

    _, _, dir_map = discover_theme_packs(wdir, themes_dir=themes_dir, out_dir=out_dir)
    pack_root = dir_map.get(pid)
    if pack_root is None:
        return None
    raw_target = pack_root / rel
    if raw_target.is_symlink():
        return None
    target = raw_target.resolve()
    if pack_root not in target.parents and target != pack_root:
        return None
    if not target.is_file():
        return None

    media_type, _ = mimetypes.guess_type(target.name)
    if target.suffix.lower() in (".js", ".mjs"):
        media_type = "text/javascript; charset=utf-8"
    elif target.suffix.lower() == ".css":
        media_type = "text/css; charset=utf-8"
    return FileResponse(
        target,
        media_type=media_type or "application/octet-stream",
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


def import_theme_zip(
    raw_bytes: bytes,
    wdir: Path,
    *,
    allow_js: bool = False,
    themes_dir: Path | None = None,
    out_dir: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """安全校验并导入 .zip 主题包至用户主题目录，返回 (http_status, json_body)。"""
    validator = _get_validator()
    with tempfile.TemporaryDirectory(prefix="panel_theme_imp_") as tmp:
        tmp_path = Path(tmp)
        pack_src, zerrs = validator.extract_zip_safely(raw_bytes, tmp_path)
        if zerrs or pack_src is None:
            return 400, {
                "ok": False,
                "detail": "；".join(zerrs) if zerrs else "压缩包解析失败",
                "errors": zerrs,
            }

        is_flat = pack_src.resolve() == tmp_path.resolve()
        rep = validator.validate_pack_dir(
            pack_src,
            allow_builtin_id=False,
            is_template=is_flat,
            strict=False,
            check_node=True,
        )
        if not rep.get("ok"):
            errs = list(rep.get("errors") or [])
            return 400, {
                "ok": False,
                "detail": "主题包体检未通过：" + "；".join(errs[:3]),
                "errors": errs,
                "warnings": list(rep.get("warnings") or []),
            }

        pid = str(rep["id"])
        manifest = rep["manifest"]
        name = str(manifest.get("name") or pid)
        if rep.get("has_js") and not allow_js:
            return 200, {
                "ok": False,
                "needs_js_confirm": True,
                "id": pid,
                "name": name,
                "files": list(rep.get("js_files") or []),
                "detail": f"主题「{name}」包含自定义交互脚本（{', '.join(rep.get('js_files') or [])}），确认信任来源后点击确定导入。",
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
    return 200, {
        "ok": True,
        "theme": installed,
        "warnings": list(rep.get("warnings") or []),
        "detail": f"已导入并就绪主题「{name}」",
    }


def remove_user_theme(pack_id: str, *, out_dir: Path | None = None) -> tuple[int, dict[str, Any]]:
    """移除用户通过 .zip 导入的主题包（内置与仓库主题受保护）。"""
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
