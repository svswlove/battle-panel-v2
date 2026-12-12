# -*- coding: utf-8 -*-
"""prewarm_focus_cah.py — 盘后焦点股 L2 主力资金（.cah）轻量预热。

定位（2026-12-12）：
  · 仅预拉高频查看焦点池（全A 880008 + 持仓 + 自选股 + 主线 S/A 级龙头，硬上限 --max 120），
    绝不拉全市场 5,500 只（遵守 postclose_chain.py:250 禁令）。
  · 复用 Hubagent/01/_tools/l2_mf.py::load_cah(..., expected8=date8)：
    磁盘已新鲜直接跳过（0 网络），仅拉缺失/过期票；单票失败不中断后续。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, List, Sequence, Tuple

PANEL_V2_DIR = Path(__file__).resolve().parents[1]
WS_DIR = PANEL_V2_DIR.parents[1]
PANEL_DIR = WS_DIR / "data" / "panel"
L2_MF_PATH = WS_DIR / "Hubagent" / "01" / "_tools" / "l2_mf.py"


def _load_l2_mf() -> Any:
    spec = importlib.util.spec_from_file_location("_prewarm_l2_mf", str(L2_MF_PATH))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 l2_mf.py: {L2_MF_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _norm_sh_sz(raw: Any) -> Tuple[str, str] | None:
    s = str(raw or "").strip().upper()
    if not s or s.endswith(".TI") or s.endswith(".BJ") or s.endswith(".CSI"):
        return None
    body, _, sfx = s.partition(".")
    if len(body) != 6 or not body.isdigit():
        return None
    if sfx in ("SH", "SZ"):
        return sfx.lower(), body
    if sfx:
        return None
    if body[0] in ("5", "6"):
        return "sh", body
    if body[0] in ("0", "1", "2", "3"):
        return "sz", body
    return None


def collect_focus_codes(panel_dir: Path = PANEL_DIR, max_n: int = 120) -> List[Tuple[str, str]]:
    """按优先级收集焦点池 (market, code6) 列表：880008 → 持仓 → 自选 → 主线 S/A 龙头。"""
    cap = max(1, min(300, int(max_n)))
    seen: set[Tuple[str, str]] = set()
    out: List[Tuple[str, str]] = []

    def _add(raw: Any) -> None:
        if len(out) >= cap:
            return
        pair = _norm_sh_sz(raw)
        if pair is None or pair in seen:
            return
        seen.add(pair)
        out.append(pair)

    # 1) 全A 指数 880008.SH
    _add("880008.SH")

    # 2) 实盘/手工持仓
    rp = _read_json(panel_dir / "real_positions.json")
    if isinstance(rp, dict):
        for field in ("positions", "manual_positions"):
            rows = rp.get(field)
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict):
                        _add(row.get("ts_code") or row.get("code") or row.get("stock_code"))

    # 3) 自选股池
    wl = _read_json(panel_dir / "watchlist.json")
    if isinstance(wl, dict) and isinstance(wl.get("items"), list):
        for it in wl["items"]:
            if isinstance(it, dict) and str(it.get("kind") or "").lower() == "stock":
                _add(it.get("code") or it.get("ts_code"))

    # 4) 主线 S/A 级龙头/中军补齐
    ml = _read_json(panel_dir / "amv_mainline_latest.json")
    if isinstance(ml, dict):
        boards = ml.get("boards") or ml.get("mainlines") or []
        if isinstance(boards, list):
            for b in boards:
                if not isinstance(b, dict):
                    continue
                grade = str(b.get("grade") or b.get("tier") or "").upper()
                if grade not in ("S", "A"):
                    continue
                for key in ("leaders", "cores", "stocks", "members"):
                    items = b.get(key)
                    if isinstance(items, list):
                        for item in items:
                            if isinstance(item, dict):
                                _add(item.get("ts_code") or item.get("code") or item.get("stock_code"))
                            else:
                                _add(item)
        ss = ml.get("stock_summary")
        if isinstance(ss, dict) and len(out) < cap:
            for code6, info in ss.items():
                if len(out) >= cap:
                    break
                if isinstance(info, dict) and str(info.get("grade") or "").upper() in ("S", "A"):
                    _add(code6)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="盘后焦点股 L2 主力资金(.cah)轻量预热")
    ap.add_argument("--date", default="", help="目标交易日 YYYYMMDD（缺省取今日）")
    ap.add_argument("--max", type=int, default=120, help="最多预热股票数（默认 120，上限 300）")
    ap.add_argument("--dry-run", action="store_true", help="只打印目标池规模与样本，不联网")
    args = ap.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass

    date8 = "".join(ch for ch in str(args.date or "") if ch.isdigit())[:8]
    if len(date8) != 8:
        date8 = datetime.now().strftime("%Y%m%d")

    codes = collect_focus_codes(PANEL_DIR, max_n=args.max)
    if args.dry_run:
        sample = [f"{m}{c}" for m, c in codes[:12]]
        print(f"[focus_cah] DRY-RUN date={date8} targets={len(codes)} sample={sample}", flush=True)
        return 0

    l2_mf = _load_l2_mf()
    t0 = time.time()
    tally = {"cache": 0, "live": 0, "cache_stale": 0, "none": 0, "error": 0}
    for mkt, c6 in codes:
        try:
            _blob, src = l2_mf.load_cah(mkt, c6, expected8=date8)
            tally[src] = tally.get(src, 0) + 1
        except Exception:  # noqa: BLE001 - 单票失败不中断整批
            tally["error"] += 1
    elapsed = time.time() - t0
    print(f"[focus_cah] date={date8} total={len(codes)} {tally} elapsed={elapsed:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
