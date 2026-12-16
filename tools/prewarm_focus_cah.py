# -*- coding: utf-8 -*-
"""prewarm_focus_cah.py — 盘后焦点股 L2 主力资金（.cah）轻量预热（上限 --max 120）。"""
from __future__ import annotations

import argparse
import importlib.util
import sys
import time
from pathlib import Path
from typing import Any, List, Sequence, Tuple

PANEL_V2_DIR = Path(__file__).resolve().parents[1]
if str(PANEL_V2_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_V2_DIR))

from tools._common import default_ws, norm_d8, read_json, today_d8, utf8_stdout  # noqa: E402

WS_DIR = default_ws()
PANEL_DIR = WS_DIR / "data" / "panel"
L2_MF_PATH = WS_DIR / "Hubagent" / "01" / "_tools" / "l2_mf.py"


def _load_l2_mf() -> Any:
    spec = importlib.util.spec_from_file_location("_prewarm_l2_mf", str(L2_MF_PATH))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 l2_mf.py: {L2_MF_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _norm_sh_sz(raw: Any) -> Tuple[str, str] | None:
    s = str(raw or "").strip().upper()
    if not s or s.endswith((".TI", ".BJ", ".CSI")):
        return None
    body, _, sfx = s.partition(".")
    if len(body) != 6 or not body.isdigit():
        return None
    if sfx in ("SH", "SZ"):
        return sfx.lower(), body
    if sfx:
        return None
    return ("sh", body) if body[0] in "56" else (("sz", body) if body[0] in "0123" else None)


def collect_focus_codes(panel_dir: Path = PANEL_DIR, max_n: int = 120) -> List[Tuple[str, str]]:
    """按优先级收集焦点池 (market, code6)：880008 → 持仓 → 自选 → 主线 S/A 龙头。"""
    cap = max(1, min(300, int(max_n)))
    seen: set[Tuple[str, str]] = set()
    out: List[Tuple[str, str]] = []

    def _add(raw: Any) -> None:
        if len(out) < cap and (pair := _norm_sh_sz(raw)) and pair not in seen:
            seen.add(pair)
            out.append(pair)

    _add("880008.SH")
    rp = read_json(panel_dir / "real_positions.json")
    if isinstance(rp, dict):
        for field in ("positions", "manual_positions"):
            for row in (rp.get(field) if isinstance(rp.get(field), list) else ()):
                if isinstance(row, dict):
                    _add(row.get("ts_code") or row.get("code") or row.get("stock_code"))

    wl = read_json(panel_dir / "watchlist.json")
    if isinstance(wl, dict) and isinstance(wl.get("items"), list):
        for it in wl["items"]:
            if isinstance(it, dict) and str(it.get("kind") or "").lower() == "stock":
                _add(it.get("code") or it.get("ts_code"))

    ml = read_json(panel_dir / "amv_mainline_latest.json")
    if isinstance(ml, dict):
        for b in (ml.get("boards") or ml.get("mainlines") or []):
            if isinstance(b, dict) and str(b.get("grade") or b.get("tier") or "").upper() in ("S", "A"):
                for key in ("leaders", "cores", "stocks", "members"):
                    for item in (b.get(key) if isinstance(b.get(key), list) else ()):
                        _add(item.get("ts_code") or item.get("code") or item.get("stock_code") if isinstance(item, dict) else item)
        ss = ml.get("stock_summary")
        if isinstance(ss, dict) and len(out) < cap:
            for c6, info in ss.items():
                if len(out) >= cap:
                    break
                if isinstance(info, dict) and str(info.get("grade") or "").upper() in ("S", "A"):
                    _add(c6)
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="盘后焦点股 L2 主力资金(.cah)轻量预热")
    ap.add_argument("--date", default="", help="目标交易日 YYYYMMDD（缺省取今日）")
    ap.add_argument("--max", type=int, default=120, help="最多预热股票数（默认 120，上限 300）")
    ap.add_argument("--dry-run", action="store_true", help="只打印目标池规模与样本，不联网")
    args = ap.parse_args(argv)
    utf8_stdout()
    date8 = norm_d8(args.date) or today_d8()
    codes = collect_focus_codes(PANEL_DIR, max_n=args.max)
    if args.dry_run:
        print(f"[focus_cah] DRY-RUN date={date8} targets={len(codes)} sample={[f'{m}{c}' for m, c in codes[:12]]}", flush=True)
        return 0
    l2_mf = _load_l2_mf()
    t0 = time.time()
    tally = {"cache": 0, "live": 0, "cache_stale": 0, "none": 0, "error": 0}
    for mkt, c6 in codes:
        try:
            _blob, src = l2_mf.load_cah(mkt, c6, expected8=date8)
            tally[src] = tally.get(src, 0) + 1
        except Exception:  # noqa: BLE001
            tally["error"] += 1
    print(f"[focus_cah] date={date8} total={len(codes)} {tally} elapsed={time.time() - t0:.1f}s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
