# -*- coding: utf-8 -*-
"""AMV 三份快照：文件 ↔ 8810 端点 逐值一致（只读文件 + HTTP GET）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools._common import default_data_dir, http_get_json, utf8_stdout  # noqa: E402

PANEL_DIR = default_data_dir() / "panel"
PAIRS = [
    ("amv_live", "amv_live.json", "/api/p/amv/live"),
    ("amv_regime_latest", "amv_regime_latest.json", "/api/p/amv/regime"),
    ("position_cap_latest", "position_cap_latest.json", "/api/p/amv/position_cap"),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="AMV 快照 文件↔端点 一致性")
    ap.add_argument("--new", default="http://127.0.0.1:8810")
    ap.add_argument("--panel-dir", default=str(PANEL_DIR))
    args = ap.parse_args(argv)
    panel, ok = Path(args.panel_dir), True
    for name, fname, path in PAIRS:
        fpath = panel / fname
        if not fpath.is_file():
            print(f"{name}: SKIP（文件不存在：{fpath}）")
            continue
        try:
            disk = json.loads(fpath.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"{name}: FAIL 文件读不出：{type(exc).__name__}: {exc}")
            ok = False
            continue
        try:
            api = http_get_json(args.new.rstrip("/") + path, timeout=15)
        except Exception as exc:  # noqa: BLE001
            print(f"{name}: FAIL 端点不可达 {path}：{type(exc).__name__}: {exc}")
            ok = False
            continue
        same = disk == api
        ok = ok and same
        print(f"{name}: equal={same}")
        if not same:
            dk, ak = (set(disk) if isinstance(disk, dict) else set()), (set(api) if isinstance(api, dict) else set())
            print(f"  顶层键：仅文件 {sorted(dk - ak)[:5]} / 仅端点 {sorted(ak - dk)[:5]}" if (dk or ak) else "  顶层键一致，差异在值层")
    return 0 if ok else 1


if __name__ == "__main__":
    utf8_stdout()
    sys.exit(main())
