# -*- coding: utf-8 -*-
"""用 eltdx 重建股票名称表 `data/stock_names.json`（A 股 names + ETF etfs 两段）。"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.core import paths as _paths  # noqa: E402
from tools._common import read_json, write_json_atomic  # noqa: E402

WS = str(_paths.WS)
OUT = os.path.join(WS, "data", "stock_names.json")


def _extract_code_name(rows) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in rows:
        code, name = str(getattr(r, "code", None) or "").strip(), str(getattr(r, "name", None) or "").strip()
        if len(code) == 6 and code.isdigit() and name:
            out[code] = name
    return out


def fetch_names() -> dict[str, str]:
    from eltdx import TdxClient  # noqa: PLC0415
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        return _extract_code_name(cli.codes.latest_stocks())


def fetch_etfs() -> dict[str, str]:
    from eltdx import TdxClient  # noqa: PLC0415
    out: dict[str, str] = {}
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        for market in ("sh", "sz"):
            out.update(_extract_code_name(cli.codes.etfs(market)))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="忽略当日缓存，强制重拉")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认 <PANEL_V2_DATA_DIR> 或 <WS>/data）")
    ap.add_argument("--out", default=None, help="输出 JSON 路径（默认 <data-dir>/stock_names.json）")
    args = ap.parse_args(argv)

    if args.out:
        out_path = Path(args.out).expanduser().resolve()
    elif args.data_dir:
        out_path = Path(args.data_dir).expanduser().resolve() / "stock_names.json"
    else:
        out_path = Path(str(_paths.DATA_DIR)) / "stock_names.json"

    today = time.strftime("%Y-%m-%d")
    if not args.force and isinstance(cached := read_json(out_path), dict):
        if cached.get("date") == today and cached.get("names") and cached.get("etfs"):
            print(f"当日缓存命中（{today}，个股 {len(cached['names'])} 条 / ETF {len(cached['etfs'])} 条），跳过")
            return 0

    t0 = time.time()
    try:
        names = fetch_names()
    except Exception as e:  # noqa: BLE001
        print(f"eltdx 取数失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if not names:
        print("eltdx 返回 0 条名称，拒绝写空表", file=sys.stderr)
        return 1

    etfs: dict[str, str] = {}
    try:
        etfs = fetch_etfs()
    except Exception as e:  # noqa: BLE001
        print(f"ETF 取数失败（本次不写 etfs 段）：{type(e).__name__}: {e}", file=sys.stderr)
    if not etfs:
        print("ETF 返回 0 条，etfs 段为空（搜索会只剩个股）", file=sys.stderr)

    doc = {"date": today, "source": "eltdx.codes.latest_stocks + codes.etfs", "count": len(names), "names": names, "etf_count": len(etfs), "etfs": etfs}
    write_json_atomic(out_path, doc, compact=True)
    print(f"已写出 {out_path}：个股 {len(names)} 条 / ETF {len(etfs)} 条，耗时 {time.time() - t0:.1f}s")
    for probe in ("688809", "600519", "000001"):
        if probe in names:
            print(f"  抽样 {probe} -> {names[probe]}")
    for probe in ("510300", "159915"):
        if probe in etfs:
            print(f"  抽样 ETF {probe} -> {etfs[probe]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
