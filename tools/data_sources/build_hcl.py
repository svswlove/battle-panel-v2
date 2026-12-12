# -*- coding: utf-8 -*-
"""HCL 高切低指标公开构建器（纯 Python 标准库 + 可选 eltdx）。

口径（教科书级公开横截面离散度，与 `data/hcl_latest.json` 完全一致）：
  - 对每个交易日 t（t >= 90），计算所有有效二级行业（L2）的 90 日区间收益率：
      `ret_i(t) = close_i(t) / close_i(t - 90) - 1`
  - 当日原始值：`hcl_raw(t) = pop_std(ret_i(t)) * 400.0`（百分点 × 4）
  - 平滑值：`hcl_smooth(t) = SMA(hcl_raw, 3)`
  - 历史分位：`pct_5y` = 最近 5 年自然日窗口（不足 5 年取全部可用历史）内 `v <= latest` 占比（%）
  - 产出路径：`{data_dir}/hcl_latest.json`（供 `app/plugins/amv/backend.py::build_hcl` 只读消费）

数据源优先级（`--source auto|db|eltdx`）：
  1. `db`：`{data_dir}/ths_index.db::index_daily`（若有 L2 close 列）→ 回退 `{data_dir}/amv_board.db::board_flow`（L2 等权合成收盘 `close`）
  2. `eltdx`：从 `ths_board.db::board(sw_level=2)` 读 L2 代码，经 `eltdx` 拉取日线（`count=1500`）
  3. `auto`：优先 `db`（当可用日期 >= 95 天），否则回退 `eltdx`

用法
    python tools/data_sources/build_hcl.py
    python tools/data_sources/build_hcl.py --data-dir D:\\d --source db
    python tools/data_sources/build_hcl.py --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"

WINDOW = 90
SMOOTH_N = 3
SERIES_TAIL = 250


def _norm_d8(raw: Any) -> str:
    s = str(raw or "").strip().replace("-", "")[:8]
    return s if len(s) == 8 and s.isdigit() else ""


def _shift_years(date8: str, years: int) -> str:
    try:
        d = dt.date(int(date8[:4]), int(date8[4:6]), int(date8[6:8]))
    except ValueError:
        return f"{int(date8[:4]) + years:04d}{date8[4:]}"
    try:
        d2 = d.replace(year=d.year + years)
    except ValueError:
        d2 = d.replace(year=d.year + years, month=2, day=28)
    return d2.strftime("%Y%m%d")


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _load_l2_codes(data_dir: Path) -> List[str]:
    ths_db = data_dir / "ths_board.db"
    if ths_db.is_file():
        con = _ro_connect(ths_db)
        try:
            if _table_exists(con, "board"):
                cols = {r[1] for r in con.execute("PRAGMA table_info(board)")}
                if "sw_level" in cols:
                    rows = [str(r[0]) for r in con.execute("SELECT code FROM board WHERE sw_level=2 ORDER BY code")]
                else:
                    rows = [str(r[0]) for r in con.execute("SELECT code FROM board ORDER BY code")]
                if rows:
                    return rows
        finally:
            con.close()
    amv_db = data_dir / "amv_board.db"
    if amv_db.is_file():
        con = _ro_connect(amv_db)
        try:
            if _table_exists(con, "sector_meta"):
                rows = [str(r[0]) for r in con.execute("SELECT code FROM sector_meta WHERE level='L2' ORDER BY code")]
                if rows:
                    return rows
            if _table_exists(con, "sector_daily"):
                rows = [str(r[0]) for r in con.execute("SELECT DISTINCT code FROM sector_daily WHERE level='L2' ORDER BY code")]
                if rows:
                    return rows
        finally:
            con.close()
    return []


def load_prices_from_db(data_dir: Path, l2_codes: Sequence[str]) -> Tuple[Dict[str, Dict[str, float]], str]:
    """从本地数据库读取 L2 日收盘价：`{code: {YYYYMMDD: close}}`。"""
    l2_set = set(l2_codes)

    # 1. 优先 ths_index.db::index_daily（若有 close 列且覆盖 L2）
    idx_db = data_dir / "ths_index.db"
    if idx_db.is_file():
        con = _ro_connect(idx_db)
        try:
            if _table_exists(con, "index_daily"):
                cols = {r[1] for r in con.execute("PRAGMA table_info(index_daily)")}
                if "close" in cols and "date" in cols and "code" in cols:
                    prices: Dict[str, Dict[str, float]] = {}
                    for d, code, c in con.execute("SELECT date, code, close FROM index_daily WHERE close > 0"):
                        sc = str(code)
                        if l2_set and sc not in l2_set:
                            continue
                        d8 = _norm_d8(d)
                        if d8:
                            prices.setdefault(sc, {})[d8] = float(c)
                    if prices:
                        return prices, "db:ths_index.index_daily"
        finally:
            con.close()

    # 2. 回退 amv_board.db::board_flow（L2 等权合成收盘）
    amv_db = data_dir / "amv_board.db"
    if amv_db.is_file():
        con = _ro_connect(amv_db)
        try:
            if _table_exists(con, "board_flow"):
                cols = {r[1] for r in con.execute("PRAGMA table_info(board_flow)")}
                if "board_code" in cols and "close" in cols:
                    prices = {}
                    for d, code, c in con.execute("SELECT date, board_code, close FROM board_flow WHERE close > 0"):
                        sc = str(code)
                        if l2_set and sc not in l2_set:
                            continue
                        d8 = _norm_d8(d)
                        if d8:
                            prices.setdefault(sc, {})[d8] = float(c)
                    if prices:
                        return prices, "db:amv_board.board_flow"
        finally:
            con.close()

    return {}, ""


def fetch_prices_from_eltdx(l2_codes: Sequence[str], count: int = 1500) -> Tuple[Dict[str, Dict[str, float]], str]:
    """经 eltdx 拉取 L2 板块指数日线（仅适用于通达信 881xxx 等指数码）。"""
    from eltdx import Client  # noqa: PLC0415

    full_codes: List[Tuple[str, str]] = []
    for c in l2_codes:
        s = str(c).strip()
        if s.endswith(".TI"):
            continue
        if len(s) == 6 and s.isdigit():
            full_codes.append((s, "sh" + s))
        elif len(s) == 8 and s[:2].lower() in ("sh", "sz", "bj"):
            full_codes.append((s[2:], s.lower()))
    if not full_codes:
        return {}, ""

    client = Client(timeout=15)
    try:
        raw = client.bars.get([fc for (_c, fc) in full_codes], period="day", count=count)
        prices: Dict[str, Dict[str, float]] = {}
        for orig, fc in full_codes:
            page = raw.get(fc)
            bars = list(getattr(page, "bars", None) or [])
            if not bars:
                continue
            dmap: Dict[str, float] = {}
            for b in bars:
                t = getattr(b, "time", None)
                d8 = t.date().strftime("%Y%m%d") if hasattr(t, "date") else _norm_d8(t)
                c_val = float(getattr(b, "close", 0.0) or 0.0)
                if d8 and c_val > 0.0:
                    dmap[d8] = c_val
            if dmap:
                prices[orig] = dmap
        return prices, "eltdx:l2-indices"
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:  # noqa: BLE001
                pass


def compute_hcl_payload(
    prices: Dict[str, Dict[str, float]],
    *,
    source: str,
    window: int = WINDOW,
    smooth_n: int = SMOOTH_N,
    min_boards: Optional[int] = None,
    asof: Optional[str] = None,
) -> Dict[str, Any]:
    """纯函数：根据 `{code: {YYYYMMDD: close}}` 计算 HCL 完整 JSON 载荷。"""
    if not prices:
        raise ValueError("HCL 输入价格表为空")

    all_dates = sorted({d for pm in prices.values() for d in pm.keys()})
    if asof:
        asof8 = _norm_d8(asof)
        all_dates = [d for d in all_dates if d <= asof8]
    if len(all_dates) <= window:
        raise ValueError(f"可用交易日仅 {len(all_dates)} 天，不足 {window + 1} 天，无法计算 {window} 日 HCL")

    need_boards = min_boards if min_boards is not None else min(20, max(3, len(prices) // 2))

    raw_series: List[Tuple[str, float]] = []
    for idx in range(window, len(all_dates)):
        cur_d = all_dates[idx]
        ref_d = all_dates[idx - window]
        rets: List[float] = []
        for pm in prices.values():
            c1 = pm.get(cur_d)
            c0 = pm.get(ref_d)
            if c1 is not None and c0 is not None and c0 > 0.0 and c1 > 0.0:
                rets.append(c1 / c0 - 1.0)
        if len(rets) < need_boards:
            continue
        mean = sum(rets) / len(rets)
        var = sum((x - mean) ** 2 for x in rets) / len(rets)
        raw_series.append((cur_d, math.sqrt(var) * 400.0))

    if not raw_series:
        raise ValueError("有效横截面样本不足，无法生成 HCL 序列")

    # 3 日 MA 平滑
    smooth_series: List[Tuple[str, float]] = []
    run_s = 0.0
    for i, (d, v) in enumerate(raw_series):
        run_s += v
        if i >= smooth_n:
            run_s -= raw_series[i - smooth_n][1]
        if i >= smooth_n - 1:
            smooth_series.append((d, run_s / float(smooth_n)))

    latest_d, latest_raw = raw_series[-1]
    latest_smooth = smooth_series[-1][1] if smooth_series else latest_raw

    # 5 年分位（不足 5 年取全部可用历史）
    cut_5y = _shift_years(latest_d, -5)
    win_5y = [v for (d, v) in raw_series if d >= cut_5y]
    if not win_5y:
        win_5y = [v for (_d, v) in raw_series]
    pct_5y = round(sum(1 for v in win_5y if v <= latest_raw) / len(win_5y) * 100.0, 1)

    chg_1d = round(latest_raw - raw_series[-2][1], 2) if len(raw_series) >= 2 else 0.0
    chg_5d = round(latest_raw - raw_series[-6][1], 2) if len(raw_series) >= 6 else 0.0

    peak_d, peak_v = max(raw_series, key=lambda x: x[1])

    fmt_raw = [[d, round(v, 2)] for (d, v) in raw_series]
    fmt_smooth = [[d, round(v, 2)] for (d, v) in smooth_series]

    return {
        "date": latest_d,
        "hcl_raw": round(latest_raw, 2),
        "hcl_smooth": round(latest_smooth, 2),
        "pct_5y": pct_5y,
        "chg_1d": chg_1d,
        "chg_5d": chg_5d,
        "peak_all": {"date": peak_d, "value": round(peak_v, 2)},
        "history_len": len(raw_series),
        "series": fmt_raw[-SERIES_TAIL:],
        "series_smooth": fmt_smooth[-SERIES_TAIL:],
        "series_all": fmt_raw,
        "series_all_smooth": fmt_smooth,
        "source": source,
        "caliber": {
            "name": "开源版 HCL 二级行业高切低离散度",
            "universe": len(prices),
            "with_data": len(prices),
            "window": f"{all_dates[0]}~{latest_d}",
            "formula": f"{window}日区间收益横截面标准差×400；{smooth_n}日MA平滑；分位取可用窗口（最长5年）",
        },
    }


def build_hcl_file(
    data_dir: Path,
    *,
    out_path: Optional[Path] = None,
    source_mode: str = "auto",
    asof: Optional[str] = None,
    prices: Optional[Dict[str, Dict[str, float]]] = None,
    window: int = WINDOW,
    min_boards: Optional[int] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """构建并原子写入 `{data_dir}/hcl_latest.json`。"""
    target = out_path or (data_dir / "hcl_latest.json")
    src_label = "injected"

    if prices is None:
        l2_codes = _load_l2_codes(data_dir)
        if source_mode in ("auto", "db"):
            db_prices, db_src = load_prices_from_db(data_dir, l2_codes)
            db_dates = {d for pm in db_prices.values() for d in pm.keys()}
            if db_prices and len(db_dates) > window:
                prices, src_label = db_prices, db_src
            elif source_mode == "db":
                raise RuntimeError(f"本地库可用交易日不足 {window + 1} 天（实得 {len(db_dates)} 天）")

        if prices is None and source_mode in ("auto", "eltdx"):
            prices, src_label = fetch_prices_from_eltdx(l2_codes)

    if not prices:
        raise RuntimeError("未能获取有效的二级行业日线数据以计算 HCL")

    payload = compute_hcl_payload(
        prices,
        source=src_label,
        window=window,
        min_boards=min_boards,
        asof=asof,
    )
    if not dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(target)
    return payload


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="HCL 高切低指标公开构建器")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    ap.add_argument("--out", default=None, help="输出路径（默认 <data-dir>/hcl_latest.json）")
    ap.add_argument("--source", choices=("auto", "db", "eltdx"), default="auto", help="数据源选择")
    ap.add_argument("--date", default=None, help="截至日 YYYY-MM-DD / YYYYMMDD")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    out_path = Path(args.out).expanduser().resolve() if args.out else (data_dir / "hcl_latest.json")
    try:
        doc = build_hcl_file(
            data_dir,
            out_path=out_path,
            source_mode=args.source,
            asof=args.date,
            dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[build_hcl] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"[build_hcl] 完成：date={doc['date']} raw={doc['hcl_raw']} smooth={doc['hcl_smooth']} "
          f"pct_5y={doc['pct_5y']}% source={doc['source']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
