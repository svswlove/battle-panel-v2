# -*- coding: utf-8 -*-
"""panel_artifacts_audit.py · 产物契约对账（只读：概览 / --unclaimed / --diff-manifests）。"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.core import paths  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="panel_artifacts_audit")
    ap.add_argument("--unclaimed", action="store_true", help="列出 data/panel 里未进契约的 json")
    ap.add_argument("--diff-manifests", action="store_true", help="插件 data.panel/data.json 声明与契约对账")
    a = ap.parse_args(argv)
    arts = json.loads(Path(paths.ARTIFACTS_CONTRACT_PATH).read_text(encoding="utf-8"))["artifacts"]

    if a.unclaimed:
        claimed = {v["path"] for v in arts.values() if v["path"].startswith("data/panel/")}
        on_disk = sorted(p.name for p in paths.PANEL_DIR.glob("*.json"))
        left = [n for n in on_disk if "data/panel/" + n not in claimed]
        print(f"data/panel 共 {len(on_disk)} 个 json；已认领 {len(on_disk) - len(left)}；未认领 {len(left)}")
        for n in left:
            print("  ", n)
        return 0

    if a.diff_manifests:
        panel = {k for k, v in arts.items() if v["whitelist_group"] == "panel"}
        js = {k for k, v in arts.items() if v["whitelist_group"] == "json"}
        bad = []
        for mf in sorted((PROJECT_ROOT / "app" / "plugins").glob("*/plugin.json")):
            data = json.loads(mf.read_text(encoding="utf-8")).get("data") or {}
            bad += [(mf.parent.name, "panel", n) for n in data.get("panel") or [] if n not in panel]
            bad += [(mf.parent.name, "json", n) for n in data.get("json") or [] if n not in js]
        print(f"插件声明缺契约：{len(bad)} 条")
        for pid, kind, name in bad:
            print(f"  {pid} {kind} {name}")
        return 0 if not bad else 1

    groups = Counter(v["whitelist_group"] for v in arts.values())
    tiers = Counter(v["tier"] for v in arts.values())
    modes = Counter((v.get("freshness_rule") or {}).get("mode") for v in arts.values())
    print(f"契约：{paths.ARTIFACTS_CONTRACT_PATH}")
    print(f"  条目 {len(arts)}；分组 {dict(groups)}；层级 {dict(tiers)}；体检模式 {dict(modes)}")
    print(f"  panel 白名单 {len(paths.READABLE_PANEL)} 项 / json 白名单 {len(paths.READABLE_JSON)} 项（core 派生）")
    print("  未认领观察池：跑 --unclaimed 看清单")
    return 0


if __name__ == "__main__":
    sys.exit(main())
