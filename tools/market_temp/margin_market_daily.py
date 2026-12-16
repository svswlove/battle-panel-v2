# -*- coding: utf-8 -*-
"""全市场两融（沪深北汇总）日序列 · 温度计资金维度（eltdx F10 market_margin_summary）。"""
from __future__ import annotations

import argparse
import math
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PANEL_DIR = Path(__file__).resolve().parents[2]
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

from tools._common import default_data_dir, default_ws, norm_d8, now_str, read_json, safe_float, write_json_atomic  # noqa: E402

WS = default_ws()
DATA_DIR = default_data_dir()
_OUT_ROOT = Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DATA_DIR / "panel_v2")
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "margin_market_series.json"

F10_MIRRORS = (
    "http://page2.tdx.com.cn:7615/TQLEX", "http://page3.tdx.com.cn:7615/TQLEX",
    "http://page1.tdx.com.cn:7615/TQLEX", "http://static.tdx.com.cn:7615/TQLEX",
)
TDX_NO_PROXY_HOSTS = ("static.tdx.com.cn", "page1.tdx.com.cn", "page2.tdx.com.cn", "page3.tdx.com.cn")
REQUIRED_MARKETS = frozenset({"012001", "012002"})
DEFAULT_SINCE = "20200101"


def _ensure_no_proxy() -> None:
    for key in ("NO_PROXY", "no_proxy"):
        cur = [x.strip() for x in (os.environ.get(key) or "").split(",") if x.strip()]
        seen = {x.lower() for x in cur}
        os.environ[key] = ",".join(cur + [h for h in TDX_NO_PROXY_HOSTS if h not in seen])


def _as_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    out = safe_float(v)
    return None if (out is None or math.isinf(out)) else out


def fetch_margin_rows(timeout: float = 12.0) -> tuple[list[dict[str, Any]], str]:
    _ensure_no_proxy()
    from eltdx import F10Client  # noqa: PLC0415
    last_err: Exception | None = None
    for mirror in F10_MIRRORS:
        try:
            rsets = getattr(F10Client(base_url=mirror, timeout=timeout).market_report("000001", "market_margin_summary"), "result_sets", None) or []
            if rows := (list(getattr(rsets[0], "rows", None) or []) if rsets else []):
                return rows, mirror
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise RuntimeError(f"eltdx market_margin_summary 全部镜像失败: {last_err}")


def load_amount_map(data_dir: Path, out_root: Path) -> dict[str, float]:
    amt_map: dict[str, float] = {}
    for p in (out_root / "thermometer" / "index_880008_series.json", data_dir / "panel" / "panic_breadth.json"):
        doc = read_json(p)
        if not isinstance(doc, dict):
            continue
        for r in doc.get("series") or []:
            d, a = norm_d8(r.get("date")), _as_float(r.get("amount"))
            if d and a is not None and a > 0:
                amt_map[d] = a / 1e8
    return amt_map


def aggregate_margin_series(raw_rows: list[dict[str, Any]], amount_map: dict[str, float] | None = None, *, since: str = DEFAULT_SINCE) -> list[dict[str, Any]]:
    by_date: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for r in raw_rows:
        if isinstance(r, dict) and (d := norm_d8(r.get("N001"))) and (mkt := str(r.get("N010") or "").strip()):
            by_date[d][mkt] = r
    daily = []
    for d in sorted(by_date):
        mkts = by_date[d]
        if not REQUIRED_MARKETS.issubset(mkts):
            continue
        vals = {k: sum((_as_float(x.get(col)) or 0.0) for x in mkts.values()) / 1e8 for k, col in (("rz_buy_yi", "N002"), ("rz_bal_yi", "N003"), ("rq_bal_yi", "N004"), ("rzrq_bal_yi", "N005"))}
        if vals["rz_bal_yi"] > 0:
            daily.append({"date": d, **{k: round(v, 4) for k, v in vals.items()}})

    amap, since8, out = amount_map or {}, norm_d8(since), []
    for i in range(1, len(daily)):
        cur, prev = daily[i], daily[i - 1]
        d = cur["date"]
        if since8 and d < since8:
            continue
        rz_net = cur["rz_bal_yi"] - prev["rz_bal_yi"]
        rz_chg = ((cur["rz_bal_yi"] / prev["rz_bal_yi"]) - 1.0) * 100.0 if prev["rz_bal_yi"] > 0 else None
        amt_yi = amap.get(d)
        ok_amt = amt_yi is not None and amt_yi > 0
        out.append({
            "date": d, "rz_bal_yi": round(cur["rz_bal_yi"], 2), "rq_bal_yi": round(cur["rq_bal_yi"], 2),
            "rzrq_bal_yi": round(cur["rzrq_bal_yi"], 2), "rz_buy_yi": round(cur["rz_buy_yi"], 2),
            "rz_net_yi": round(rz_net, 4), "rz_chg_pct": None if rz_chg is None else round(rz_chg, 4),
            "amount_yi": None if amt_yi is None else round(amt_yi, 2),
            "rz_net_pct_amt": round(rz_net / amt_yi * 100.0, 4) if ok_amt else None,  # type: ignore[operator]
            "rz_buy_pct_amt": round(cur["rz_buy_yi"] / amt_yi * 100.0, 4) if ok_amt else None,  # type: ignore[operator]
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="全市场两融（沪深北汇总）日序列：eltdx F10")
    for opt, kw in (("--dry-run", {"action": "store_true"}), ("--since", {"default": DEFAULT_SINCE}), ("--data-dir", {"default": None}), ("--out", {"default": None}), ("--timeout", {"type": float, "default": 12.0})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args()

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DATA_DIR
    out_root = data_dir / "panel_v2" if args.data_dir else _OUT_ROOT
    raw_rows, mirror = fetch_margin_rows(timeout=args.timeout)
    series = aggregate_margin_series(raw_rows, load_amount_map(data_dir, out_root), since=args.since)
    if not series:
        raise SystemExit("未聚合出任何有效两融日序列，无法落盘")

    last = series[-1]
    pct_s = "缺" if last["rz_net_pct_amt"] is None else f"{last['rz_net_pct_amt']:+.4f}"
    print(f"mirror={mirror} 原始={len(raw_rows)} 行 -> 聚合 {len(series)} 日 ({series[0]['date']}..{last['date']}) 最新 {last['date']}: 余额 {last['rz_bal_yi']:.2f} 亿 净买 {last['rz_net_yi']:+.2f} 亿 占成交 {pct_s}%")
    if args.dry_run:
        print("dry-run：不写文件")
        return 0
    doc = {
        "meta": {
            "source": "eltdx F10 market_margin_summary (012001+012002+012046 沪深北全市场汇总)", "mirror": mirror,
            "caliber": "rz_net_yi = 当日融资余额 - 上一交易日融资余额（亿元）；rz_net_pct_amt = 融资净买入 / 全A成交额 × 100%",
            "t_plus_1": "交易所 T+1 晨间披露，盘后最新通常为 T-1", "first": series[0]["date"], "last": last["date"],
            "rows": len(series), "with_amount_rows": sum(1 for r in series if r.get("rz_net_pct_amt") is not None), "updated_at": now_str(),
        },
        "series": series,
    }
    primary = out_root / "thermometer" / "margin_market_series.json"
    for tgt in dict.fromkeys([primary] + ([Path(args.out).expanduser().resolve()] if args.out else [])):
        write_json_atomic(tgt, doc, compact=True)
        print(f"已写 {tgt}（{len(series)} 日，最新 {last['date']}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
