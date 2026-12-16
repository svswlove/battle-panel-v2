# -*- coding: utf-8 -*-
"""HCL 高切低指标公开构建器（纯 stdlib + 可选 eltdx），产出 `{data_dir}/hcl_latest.json`。"""
from __future__ import annotations

import argparse, datetime as dt, math, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR_DEFAULT = _u.ROOT, _u.default_ws(), _u.default_data_dir()
WINDOW, SMOOTH_N, SERIES_TAIL = 90, 3, 250

def _shift_years(date8: str, years: int) -> str:
    try:
        d = dt.date(int(date8[:4]), int(date8[4:6]), int(date8[6:8]))
        try:
            return d.replace(year=d.year + years).strftime("%Y%m%d")
        except ValueError:
            return d.replace(year=d.year + years, month=2, day=28).strftime("%Y%m%d")
    except ValueError:
        return f"{int(date8[:4]) + years:04d}{date8[4:]}"
def _load_l2_codes(data_dir: Path) -> List[str]:
    checks = (
        (data_dir / "ths_board.db", "board", lambda cols: "SELECT code FROM board WHERE sw_level=2 ORDER BY code" if "sw_level" in cols else "SELECT code FROM board ORDER BY code"),
        (data_dir / "amv_board.db", "sector_meta", lambda _: "SELECT code FROM sector_meta WHERE level='L2' ORDER BY code"),
        (data_dir / "amv_board.db", "sector_daily", lambda _: "SELECT DISTINCT code FROM sector_daily WHERE level='L2' ORDER BY code"),
    )
    for db, tbl, sql_fn in checks:
        if not db.is_file():
            continue
        con = _u.ro_connect(db)
        try:
            if _u.table_exists(con, tbl) and (rows := [str(r[0]) for r in con.execute(sql_fn({r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}))]):
                return rows
        finally:
            con.close()
    return []
def load_prices_from_db(data_dir: Path, l2_codes: Sequence[str]) -> Tuple[Dict[str, Dict[str, float]], str]:
    l2_set = set(l2_codes)
    for db, tbl, col, label in ((data_dir / "ths_index.db", "index_daily", "code", "db:ths_index.index_daily"),
                                (data_dir / "amv_board.db", "board_flow", "board_code", "db:amv_board.board_flow")):
        if not db.is_file():
            continue
        con = _u.ro_connect(db)
        try:
            if _u.table_exists(con, tbl) and {"date", "close", col}.issubset({r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}):
                prices: Dict[str, Dict[str, float]] = {}
                for d, code, c in con.execute(f"SELECT date, {col}, close FROM {tbl} WHERE close > 0"):
                    if (d8 := _u.norm_d8(d)) and (not l2_set or str(code) in l2_set):
                        prices.setdefault(str(code), {})[d8] = float(c)
                if prices:
                    return prices, label
        finally:
            con.close()
    return {}, ""
def fetch_prices_from_eltdx(l2_codes: Sequence[str], count: int = 1500) -> Tuple[Dict[str, Dict[str, float]], str]:
    from eltdx import Client  # noqa: PLC0415
    full_codes = [(s, "sh" + s) if (len(s) == 6 and s.isdigit()) else (s[2:], s.lower())
                  for c in l2_codes if not (s := str(c).strip()).endswith(".TI")
                  and ((len(s) == 6 and s.isdigit()) or (len(s) == 8 and s[:2].lower() in ("sh", "sz", "bj")))]
    if not full_codes:
        return {}, ""
    client = Client(timeout=15)
    try:
        raw, prices = client.bars.get([fc for _, fc in full_codes], period="day", count=count), {}
        for orig, fc in full_codes:
            dmap = {d8: cv for b in (getattr(raw.get(fc), "bars", None) or ())
                    if (d8 := (b.time.date().strftime("%Y%m%d") if hasattr(getattr(b, "time", None), "date") else _u.norm_d8(getattr(b, "time", None))))
                    and (cv := float(getattr(b, "close", 0.0) or 0.0)) > 0.0}
            if dmap:
                prices[orig] = dmap
        return prices, "eltdx:l2-indices"
    finally:
        _u.close_client(client)

def compute_hcl_payload(prices: Dict[str, Dict[str, float]], *, source: str, window: int = WINDOW, smooth_n: int = SMOOTH_N, min_boards: Optional[int] = None, asof: Optional[str] = None) -> Dict[str, Any]:
    if not prices:
        raise ValueError("HCL 输入价格表为空")
    all_dates = sorted({d for pm in prices.values() for d in pm})
    if asof:
        all_dates = [d for d in all_dates if d <= _u.norm_d8(asof)]
    if len(all_dates) <= window:
        raise ValueError(f"可用交易日仅 {len(all_dates)} 天，不足 {window + 1} 天")
    need_boards = min_boards if min_boards is not None else min(20, max(3, len(prices) // 2))
    raw_series: List[Tuple[str, float]] = []
    for idx in range(window, len(all_dates)):
        cur_d, ref_d = all_dates[idx], all_dates[idx - window]
        rets = [pm[cur_d] / pm[ref_d] - 1.0 for pm in prices.values() if (pm.get(cur_d) or 0.0) > 0.0 and (pm.get(ref_d) or 0.0) > 0.0]
        if len(rets) >= need_boards:
            mean = sum(rets) / len(rets)
            raw_series.append((cur_d, math.sqrt(sum((x - mean) ** 2 for x in rets) / len(rets)) * 400.0))
    if not raw_series:
        raise ValueError("有效横截面样本不足，无法生成 HCL 序列")
    smooth_series, run_s = [], 0.0
    for i, (d, v) in enumerate(raw_series):
        run_s += v - (raw_series[i - smooth_n][1] if i >= smooth_n else 0.0)
        if i >= smooth_n - 1:
            smooth_series.append((d, run_s / float(smooth_n)))
    latest_d, latest_raw = raw_series[-1]
    latest_smooth = smooth_series[-1][1] if smooth_series else latest_raw
    win_5y = [v for d, v in raw_series if d >= _shift_years(latest_d, -5)] or [v for _, v in raw_series]
    peak_d, peak_v = max(raw_series, key=lambda x: x[1])
    fmt_raw, fmt_smooth = [[d, round(v, 2)] for d, v in raw_series], [[d, round(v, 2)] for d, v in smooth_series]
    return {
        "date": latest_d, "hcl_raw": round(latest_raw, 2), "hcl_smooth": round(latest_smooth, 2),
        "pct_5y": round(sum(1 for v in win_5y if v <= latest_raw) / len(win_5y) * 100.0, 1),
        "chg_1d": round(latest_raw - raw_series[-2][1], 2) if len(raw_series) >= 2 else 0.0,
        "chg_5d": round(latest_raw - raw_series[-6][1], 2) if len(raw_series) >= 6 else 0.0,
        "peak_all": {"date": peak_d, "value": round(peak_v, 2)}, "history_len": len(raw_series),
        "series": fmt_raw[-SERIES_TAIL:], "series_smooth": fmt_smooth[-SERIES_TAIL:],
        "series_all": fmt_raw, "series_all_smooth": fmt_smooth, "source": source,
        "caliber": {"name": "开源版 HCL 二级行业高切低离散度", "universe": len(prices), "with_data": len(prices),
                    "window": f"{all_dates[0]}~{latest_d}", "formula": f"{window}日区间收益横截面标准差×400；{smooth_n}日MA平滑；分位取可用窗口（最长5年）"},
    }

def build_hcl_file(data_dir: Path, *, out_path: Optional[Path] = None, source_mode: str = "auto", asof: Optional[str] = None, prices: Optional[Dict[str, Dict[str, float]]] = None, window: int = WINDOW, min_boards: Optional[int] = None, dry_run: bool = False) -> Dict[str, Any]:
    target, src_label = out_path or (data_dir / "hcl_latest.json"), "injected"
    if prices is None:
        l2_codes = _load_l2_codes(data_dir)
        if source_mode in ("auto", "db"):
            db_prices, db_src = load_prices_from_db(data_dir, l2_codes)
            db_dates = {d for pm in db_prices.values() for d in pm}
            if db_prices and len(db_dates) > window:
                prices, src_label = db_prices, db_src
            elif source_mode == "db":
                raise RuntimeError(f"本地库可用交易日不足 {window + 1} 天（实得 {len(db_dates)} 天）")
        if prices is None and source_mode in ("auto", "eltdx"):
            prices, src_label = fetch_prices_from_eltdx(l2_codes)
    if not prices:
        raise RuntimeError("未能获取有效的二级行业日线数据以计算 HCL")
    payload = compute_hcl_payload(prices, source=src_label, window=window, min_boards=min_boards, asof=asof)
    if not dry_run:
        _u.write_json_atomic(target, payload)
    return payload
def main(argv: Optional[Sequence[str]] = None) -> int:
    _u.utf8_stdout()
    ap = argparse.ArgumentParser(description="HCL 高切低指标公开构建器")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--out", {}), ("--source", {"choices": ("auto", "db", "eltdx"), "default": "auto"}), ("--date", {}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    ddir = Path(args.data_dir).expanduser().resolve()
    try:
        doc = build_hcl_file(ddir, out_path=_u.resolve_path(args.out, ddir / "hcl_latest.json"), source_mode=args.source, asof=args.date, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001
        print(f"[build_hcl] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"[build_hcl] 完成：date={doc['date']} raw={doc['hcl_raw']} smooth={doc['hcl_smooth']} pct_5y={doc['pct_5y']}% source={doc['source']}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
