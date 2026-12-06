# -*- coding: utf-8 -*-
"""panel_artifacts_audit.py · 产物契约对账（只读）

用法：
  python tools/panel_artifacts_audit.py              # 契约概览（分组/层级/体检模式计数）
  python tools/panel_artifacts_audit.py --unclaimed  # data/panel 里没进契约的 json（观察池）
  python tools/panel_artifacts_audit.py --diff-manifests  # 插件声明 vs 契约（应为空）

只读：不写任何文件、不碰生产数据。为的是「新增读取口时先登记」这条规矩有个随手可跑的对账口。
"""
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


def _load():
    with open(paths.ARTIFACTS_CONTRACT_PATH, encoding="utf-8") as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="panel_artifacts_audit")
    ap.add_argument("--unclaimed", action="store_true", help="列出 data/panel 里未进契约的 json")
    ap.add_argument("--diff-manifests", action="store_true", help="插件 data.panel/data.json 声明与契约对账")
    a = ap.parse_args(argv)

    doc = _load()
    arts = doc["artifacts"]
    groups = Counter(v["whitelist_group"] for v in arts.values())
    tiers = Counter(v["tier"] for v in arts.values())
    modes = Counter((v.get("freshness_rule") or {}).get("mode") for v in arts.values())

    if a.unclaimed:
        claimed = {v["path"] for v in arts.values() if v["path"].startswith("data/panel/")}
        on_disk = sorted(p.name for p in paths.PANEL_DIR.glob("*.json"))
        left = [n for n in on_disk if "data/panel/" + n not in claimed]
        print("data/panel 共 %d 个 json；已认领 %d；未认领 %d" % (len(on_disk), len(on_disk) - len(left), len(left)))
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
        print("插件声明缺契约：%d 条" % len(bad))
        for pid, kind, name in bad:
            print("  %s %s %s" % (pid, kind, name))
        return 0 if not bad else 1

    print("契约：%s" % paths.ARTIFACTS_CONTRACT_PATH)
    print("  条目 %d；分组 %s；层级 %s；体检模式 %s"
          % (len(arts), dict(groups), dict(tiers), dict(modes)))
    print("  panel 白名单 %d 项 / json 白名单 %d 项（core 派生）"
          % (len(paths.READABLE_PANEL), len(paths.READABLE_JSON)))
    print("  未认领观察池：跑 --unclaimed 看清单")
    return 0


if __name__ == "__main__":
    sys.exit(main())
