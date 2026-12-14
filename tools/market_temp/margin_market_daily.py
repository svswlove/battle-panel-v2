# -*- coding: utf-8 -*-
"""全市场两融（沪深北汇总）日序列 · 温度计资金维度（eltdx F10 market_margin_summary）。

## 数据源与口径

- 接口：`eltdx.F10Client.market_report("000001", "market_margin_summary")`
  （底层 `CWServ.skef10_dpzx_rzrq`，1 次请求 ~0.5s 拿 2010-03-31 至今沪/深/北全市场汇总）。
- 完整性闸门：单日必须同时具备沪市（`012001`）与深市（`012002`）才成行；北交所（`012046`，
  2023-02 起）存在即并入，杜绝半市场残缺日入库。
- 指标口径（全部亿元 / %）：
  - `rz_buy_yi` = 当日全市场融资买入额（元 ÷ 1e8）
  - `rz_bal_yi` = 当日全市场融资余额（元 ÷ 1e8）
  - `rq_bal_yi` = 当日全市场融券余额（元 ÷ 1e8）
  - `rzrq_bal_yi` = 当日全市场融资融券余额（元 ÷ 1e8）
  - `rz_net_yi` = 当日融资余额 − 上一交易日融资余额（亿元，与东财 RZJME 精确一致）
  - `rz_chg_pct` = 融资余额日环比 %
  - `amount_yi` = 全A当日成交额（只读自 `data/panel/panic_breadth.json`，回退 `index_880008_series.json`）
  - `rz_net_pct_amt` = `rz_net_yi / amount_yi * 100`（融资净买入占全A成交额 %，温度计 250 日分位主指标）
  - `rz_buy_pct_amt` = `rz_buy_yi / amount_yi * 100`（融资买入占全A成交额 %）
- T+1 说明：交易所固定在次一交易日晨间（~08:30）披露两融余额，盘后最新通常为 T-1。

## 用法

```powershell
python projects/panel-v2/tools/market_temp/margin_market_daily.py
python projects/panel-v2/tools/market_temp/margin_market_daily.py --dry-run
```
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PANEL_DIR = Path(__file__).resolve().parents[2]
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else PANEL_DIR.parents[1]
DATA_DIR = (
    Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_DATA_DIR")
    else (WS / "data")
)
_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (DATA_DIR / "panel_v2")
)
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "margin_market_series.json"

#: F10 镜像优先级（实测 page2/page3 ~0.5s 极速稳定，绕过系统代理）
F10_MIRRORS: Tuple[str, ...] = (
    "http://page2.tdx.com.cn:7615/TQLEX",
    "http://page3.tdx.com.cn:7615/TQLEX",
    "http://page1.tdx.com.cn:7615/TQLEX",
    "http://static.tdx.com.cn:7615/TQLEX",
)
TDX_NO_PROXY_HOSTS = (
    "static.tdx.com.cn",
    "page1.tdx.com.cn",
    "page2.tdx.com.cn",
    "page3.tdx.com.cn",
)
REQUIRED_MARKETS = frozenset({"012001", "012002"})
DEFAULT_SINCE = "20200101"


def _ensure_no_proxy() -> None:
    """确保 TDX F10 域名不走本地代理（避免 Windows 代理导致的超时）。"""
    for key in ("NO_PROXY", "no_proxy"):
        cur = [x.strip() for x in (os.environ.get(key) or "").split(",") if x.strip()]
        seen = {x.lower() for x in cur}
        for host in TDX_NO_PROXY_HOSTS:
            if host not in seen:
                cur.append(host)
                seen.add(host)
        os.environ[key] = ",".join(cur)


def _as_float(v: Any) -> Optional[float]:
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    if out != out or out in (float("inf"), float("-inf")):
        return None
    return out


def fetch_margin_rows(timeout: float = 12.0) -> Tuple[List[Dict[str, Any]], str]:
    """通过 eltdx F10Client 拉取全市场两融日频原始表，按镜像顺序兜底。"""
    _ensure_no_proxy()
    from eltdx import F10Client  # noqa: PLC0415

    last_err: Optional[Exception] = None
    for mirror in F10_MIRRORS:
        try:
            f10 = F10Client(base_url=mirror, timeout=timeout)
            res = f10.market_report("000001", "market_margin_summary")
            rsets = getattr(res, "result_sets", None) or []
            rows = list(getattr(rsets[0], "rows", None) or []) if rsets else []
            if rows:
                return rows, mirror
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            continue
    raise RuntimeError(f"eltdx market_margin_summary 全部镜像失败: {last_err}")


def load_amount_map(data_dir: Path, out_root: Path) -> Dict[str, float]:
    """只读全A每日成交额（亿元）：优先 panic_breadth.json，缺日补 index_880008_series.json。"""
    amt_map: Dict[str, float] = {}
    idx_path = out_root / "thermometer" / "index_880008_series.json"
    if idx_path.is_file():
        try:
            doc = json.loads(idx_path.read_text(encoding="utf-8"))
            for r in doc.get("series") or []:
                d = str(r.get("date") or "").replace("-", "")[:8]
                a = _as_float(r.get("amount"))
                if len(d) == 8 and a is not None and a > 0:
                    amt_map[d] = a / 1e8
        except (OSError, ValueError):
            pass

    pb_path = data_dir / "panel" / "panic_breadth.json"
    if pb_path.is_file():
        try:
            doc = json.loads(pb_path.read_text(encoding="utf-8"))
            for r in doc.get("series") or []:
                d = str(r.get("date") or "").replace("-", "")[:8]
                a = _as_float(r.get("amount"))
                if len(d) == 8 and a is not None and a > 0:
                    amt_map[d] = a / 1e8
        except (OSError, ValueError):
            pass
    return amt_map


def aggregate_margin_series(
    raw_rows: List[Dict[str, Any]],
    amount_map: Optional[Dict[str, float]] = None,
    *,
    since: str = DEFAULT_SINCE,
) -> List[Dict[str, Any]]:
    """按交易日聚合沪深北全市场两融余额、净买入与占成交比（升序）。"""
    by_date: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        d = str(r.get("N001") or "").replace("-", "")[:8]
        mkt = str(r.get("N010") or "").strip()
        if len(d) != 8 or not d.isdigit() or not mkt:
            continue
        by_date[d][mkt] = r

    daily: List[Dict[str, Any]] = []
    for d in sorted(by_date):
        mkts = by_date[d]
        if not REQUIRED_MARKETS.issubset(mkts.keys()):
            continue
        rz_buy = sum((_as_float(x.get("N002")) or 0.0) for x in mkts.values()) / 1e8
        rz_bal = sum((_as_float(x.get("N003")) or 0.0) for x in mkts.values()) / 1e8
        rq_bal = sum((_as_float(x.get("N004")) or 0.0) for x in mkts.values()) / 1e8
        rzrq_bal = sum((_as_float(x.get("N005")) or 0.0) for x in mkts.values()) / 1e8
        if rz_bal <= 0:
            continue
        daily.append({
            "date": d,
            "rz_buy_yi": round(rz_buy, 4),
            "rz_bal_yi": round(rz_bal, 4),
            "rq_bal_yi": round(rq_bal, 4),
            "rzrq_bal_yi": round(rzrq_bal, 4),
        })

    amap = amount_map or {}
    since8 = str(since or "").replace("-", "")[:8]
    out: List[Dict[str, Any]] = []
    for i in range(1, len(daily)):
        cur = daily[i]
        prev = daily[i - 1]
        d = cur["date"]
        if since8 and d < since8:
            continue
        rz_net = cur["rz_bal_yi"] - prev["rz_bal_yi"]
        rz_chg = ((cur["rz_bal_yi"] / prev["rz_bal_yi"]) - 1.0) * 100.0 if prev["rz_bal_yi"] > 0 else None
        amt_yi = amap.get(d)
        net_pct = (rz_net / amt_yi * 100.0) if (amt_yi is not None and amt_yi > 0) else None
        buy_pct = (cur["rz_buy_yi"] / amt_yi * 100.0) if (amt_yi is not None and amt_yi > 0) else None
        out.append({
            "date": d,
            "rz_bal_yi": round(cur["rz_bal_yi"], 2),
            "rq_bal_yi": round(cur["rq_bal_yi"], 2),
            "rzrq_bal_yi": round(cur["rzrq_bal_yi"], 2),
            "rz_buy_yi": round(cur["rz_buy_yi"], 2),
            "rz_net_yi": round(rz_net, 4),
            "rz_chg_pct": None if rz_chg is None else round(rz_chg, 4),
            "amount_yi": None if amt_yi is None else round(amt_yi, 2),
            "rz_net_pct_amt": None if net_pct is None else round(net_pct, 4),
            "rz_buy_pct_amt": None if buy_pct is None else round(buy_pct, 4),
        })
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="全市场两融（沪深北汇总）日序列：eltdx F10 market_margin_summary")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--since", default=DEFAULT_SINCE, help="保留起始日期 YYYYMMDD（默认 20200101）")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认推导 <WS>/data）")
    ap.add_argument("--out", default=None, help="可选额外输出 JSON 路径")
    ap.add_argument("--timeout", type=float, default=12.0, help="单镜像请求超时秒数")
    args = ap.parse_args()

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DATA_DIR
    out_root = data_dir / "panel_v2" if args.data_dir else _OUT_ROOT

    raw_rows, mirror = fetch_margin_rows(timeout=args.timeout)
    amt_map = load_amount_map(data_dir, out_root)
    series = aggregate_margin_series(raw_rows, amt_map, since=args.since)
    if not series:
        raise SystemExit("未聚合出任何有效两融日序列，无法落盘")

    last = series[-1]
    print(
        "mirror=%s 原始=%d 行 -> 聚合 %d 日 (%s..%s) 最新 %s: 余额 %.2f 亿 净买 %+.2f 亿 占成交 %s%%"
        % (
            mirror,
            len(raw_rows),
            len(series),
            series[0]["date"],
            last["date"],
            last["date"],
            last["rz_bal_yi"],
            last["rz_net_yi"],
            "缺" if last["rz_net_pct_amt"] is None else f"{last['rz_net_pct_amt']:+.4f}",
        )
    )

    if args.dry_run:
        print("dry-run：不写文件")
        return 0

    doc = {
        "meta": {
            "source": "eltdx F10 market_margin_summary (012001+012002+012046 沪深北全市场汇总)",
            "mirror": mirror,
            "caliber": "rz_net_yi = 当日融资余额 - 上一交易日融资余额（亿元）；rz_net_pct_amt = 融资净买入 / 全A成交额 × 100%",
            "t_plus_1": "交易所 T+1 晨间披露，盘后最新通常为 T-1",
            "first": series[0]["date"],
            "last": last["date"],
            "rows": len(series),
            "with_amount_rows": sum(1 for r in series if r.get("rz_net_pct_amt") is not None),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "series": series,
    }

    primary_file = out_root / "thermometer" / "margin_market_series.json"
    targets = [primary_file]
    if args.out:
        extra = Path(args.out).expanduser().resolve()
        if extra != primary_file:
            targets.append(extra)

    payload = json.dumps(doc, ensure_ascii=False)
    for tgt in targets:
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tmp = tgt.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, tgt)
        print("已写 %s（%d 日，最新 %s）" % (tgt, len(series), last["date"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
