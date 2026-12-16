# -*- coding: utf-8 -*-
"""把外部口径库同步进 panel-v2（app/lib/*.py）并记录 sha256 到 app/lib/VENDOR.json。"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WS = ROOT.parents[1]
LIB_DIR = ROOT / "app" / "lib"
MANIFEST = LIB_DIR / "VENDOR.json"

LIBS = {
    "amv_contrib": WS / "夏天-activity" / "工具" / "amv_contrib.py",
    "amv_regime": WS / "夏天-activity" / "工具" / "amv_regime.py",
    "amv_struct_tag": WS / "夏天-activity" / "工具" / "amv_struct_tag.py",
    "panel_scores": WS / "夏天-activity" / "工具" / "panel_scores.py",
    "indicators": WS / "engine" / "common" / "indicators.py",
    "panic_breadth": WS / "engine" / "collectors" / "panic_breadth.py",
}
LIBS_FROZEN: dict[str, str] = {}
WEB_FILES: tuple[str, ...] = ()

LIB_PATCHES: dict[str, tuple[tuple[str, str], ...]] = {
    "amv_regime": ((
        "WS = r'C:\\Users\\65442\\Desktop\\OH-WorkSpace'",
        'WS = os.environ.get("PANEL_V2_WS") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))',
    ),),
    "amv_contrib": ((
        '    W = r"C:\\Users\\65442\\Desktop\\OH-WorkSpace"',
        '    W = os.environ.get("PANEL_V2_WS") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))',
    ),),
    "panic_breadth": (
        ("sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n\nfrom common.paths import DB_PATH, PANEL_DIR, QMT312_DIR  # noqa: E402",
         '_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n'
         '_WS = os.environ.get("PANEL_V2_WS") or _REPO_ROOT\n'
         '_DATA_DIR = os.environ.get("PANEL_V2_DATA_DIR") or os.path.join(_WS, "data")\n'
         'DB_PATH = os.path.join(_DATA_DIR, "track_pool.db")\nPANEL_DIR = os.path.join(_DATA_DIR, "panel")\nQMT312_DIR = os.path.join(_WS, "envs", "qmt312")'),
        ('TDX_SH_LDAY = r"C:\\new_tdx_zyb\\zd_zyb\\vipdoc\\sh\\lday"',
         '_TDX_HOME = os.environ.get("TDX_HOME", "")\nTDX_SH_LDAY = os.path.join(_TDX_HOME, "zd_zyb", "vipdoc", "sh", "lday") if _TDX_HOME else ""'),
    ),
}


def _read_text_bytes(p: Path) -> tuple[str, str]:
    raw = p.read_bytes()
    return raw.decode("utf-8"), ("\r\n" if b"\r\n" in raw else "\n")


def _apply_patches(text: str, patches: tuple, nl: str, tag: str, applied: list[str]) -> str:
    for old, new in patches:
        o, n = old.replace("\n", nl), new.replace("\n", nl)
        if n.split(nl)[-1] in text and o not in text:
            continue
        if o in text:
            text = text.replace(o, n, 1)
            applied.append(f"{tag} {o.strip()[:40]}")
    return text


def apply_lib_patches() -> list[str]:
    applied: list[str] = []
    for name, patches in LIB_PATCHES.items():
        dst = LIB_DIR / f"{name}.py"
        if dst.is_file():
            src, nl = _read_text_bytes(dst)
            if (new_src := _apply_patches(src, patches, nl, f"lib:{name}", applied)) != src:
                dst.write_bytes(new_src.encode("utf-8"))
    return applied


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest() -> dict:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"libs": {}, "web": {}}
    except Exception:
        return {"libs": {}, "web": {}}


def plan() -> tuple[list[tuple[str, Path, Path]], list[str]]:
    jobs, missing = [], []
    for name, src in LIBS.items():
        if name in LIBS_FROZEN:
            continue
        if src.is_file():
            jobs.append((f"lib:{name}", src, LIB_DIR / f"{name}.py"))
        else:
            missing.append(f"lib:{name} <- {src}")
    return jobs, missing


def do_check() -> int:
    jobs, missing = plan()
    mf, stale, ok = load_manifest(), [], 0
    for key, src, dst in jobs:
        bucket, name = ("libs" if key.startswith("lib:") else "web"), key.split(":", 1)[1]
        rec = (mf.get(bucket) or {}).get(name) or {}
        if not dst.is_file():
            stale.append(f"{key}: 副本不存在 {dst}")
        elif rec.get("source_sha256") != (src_h := sha256(src)):
            stale.append(f"{key}: 源文件已更新（{rec.get('source_sha256', '?')[:8]} → {src_h[:8]}）")
        elif (loc_h := sha256(dst)) != (expect := rec.get("local_sha256") or src_h):
            stale.append(f"{key}: 副本与记录不符（期望 {expect[:8]} / 实际 {loc_h[:8]}）")
        else:
            ok += 1
    if missing:
        print("缺失源文件:\n  - " + "\n  - ".join(missing))
    if stale:
        print("副本过期:\n  - " + "\n  - ".join(stale) + "\n修复：python tools/sync_vendor.py")
        return 1
    print(f"vendor 一致：{ok} 个文件与源相同")
    return 0


def do_sync() -> int:
    jobs, missing = plan()
    LIB_DIR.mkdir(parents=True, exist_ok=True)
    mf: dict[str, dict] = {"libs": {}}
    for key, src, dst in jobs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        mf["libs"][key.split(":", 1)[1]] = {
            "source": str(src.relative_to(WS)).replace("\\", "/"),
            "source_sha256": sha256(src), "bytes": src.stat().st_size,
        }
    MANIFEST.write_text(json.dumps(mf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    apply_lib_patches()
    for key, _src, dst in jobs:
        if dst.is_file():
            mf["libs"][key.split(":", 1)[1]]["local_sha256"] = sha256(dst)
    MANIFEST.write_text(json.dumps(mf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if missing:
        print("缺失源文件已跳过:\n  - " + "\n  - ".join(missing))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    return do_check() if ap.parse_args().check else do_sync()


if __name__ == "__main__":
    sys.exit(main())
