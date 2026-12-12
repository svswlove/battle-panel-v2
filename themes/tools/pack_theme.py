#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""作战面板 v2 · 主题包打包工具（纯 stdlib，校验通过后输出 .paneltheme.zip）。

用法：
  python themes/tools/pack_theme.py themes/packs/my-theme
  python themes/tools/pack_theme.py themes/packs/my-theme --out dist/my-theme.zip
"""
from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import validate_theme  # noqa: E402


def pack_theme(pack_dir: Path, out_path: Path | None = None) -> Path:
    rep = validate_theme.validate_pack_dir(pack_dir, allow_builtin_id=True, strict=False)
    if not rep["ok"]:
        raise ValueError("主题包体检未通过：\n" + "\n".join(rep["errors"]))

    manifest = rep["manifest"]
    pid = rep["id"]
    ver = str(manifest.get("version") or "1.0.0")
    target = out_path or (pack_dir.parent / f"{pid}-{ver}.paneltheme.zip")
    target.parent.mkdir(parents=True, exist_ok=True)

    root = pack_dir.resolve()
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(root.rglob("*")):
            if not item.is_file() or item.is_symlink():
                continue
            rel = item.relative_to(root).as_posix()
            if rel.startswith("__MACOSX/") or item.name == ".DS_Store":
                continue
            zf.write(item, arcname=f"{pid}/{rel}")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包作战面板 v2 主题为 .paneltheme.zip")
    parser.add_argument("pack_dir", type=Path, help="主题包目录（含 theme.json）")
    parser.add_argument("--out", type=Path, default=None, help="输出 zip 路径")
    args = parser.parse_args(argv)
    try:
        out = pack_theme(args.pack_dir, args.out)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    print(f"[OK] 已生成主题压缩包: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
