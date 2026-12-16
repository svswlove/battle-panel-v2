# -*- coding: utf-8 -*-
"""板块份额日序 + 板块温度 · 同花顺板块成分合成（写 amv_board.db::sector_daily 与 sector_temp_latest.json）。"""
from __future__ import annotations

import argparse, collections, sqlite3, sys, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR_DEFAULT = _u.ROOT, _u.default_ws(), _u.default_data_dir()
AMV_DDL, STOCK_RE = _u.AMV_BOARD_DDL, _u.STOCK_RE
write_amv_board, write_sector_temp = _u.write_amv_board, _u.write_sector_temp
LEVEL, SW_LEVEL_L2, MA_N, MIN_MA_BARS, INDEX_BASE = "L2", 2, 10, 3, 1000.0
CALIBER, ENGINE, PCT_CALIBER, BOARD_SOURCE = "成交额份额（同花顺板块成分合成）", "turnover_share v1（非 AMV）", "成分成交额加权合成（非官方板块指数）", "ths"
ERRORS: List[Dict[str, str]] = []

def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    _u.log(f"  [err:{stage}] {msg}")

def load_boards(db_path: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]]]:
    con = _u.ro_connect(db_path, row_factory=True)
    try:
        boards = {str(r["code"]): {"name": str(r["name"]), "members": []}
                  for r in con.execute("SELECT code,name FROM board WHERE sw_level=? ORDER BY code", (SW_LEVEL_L2,))}
        if not boards:
            return {}, {}
        seen: Dict[str, List[str]] = collections.defaultdict(list)
        for r in con.execute("SELECT bm.board_code AS bc, bm.stock AS s FROM board_member bm JOIN board b ON b.code=bm.board_code WHERE b.sw_level=?", (SW_LEVEL_L2,)):
            code, stock = str(r["bc"]), str(r["s"]).strip()
            if code in boards and STOCK_RE.match(stock):
                boards[code]["members"].append(stock)
                seen[stock].append(code)
    finally:
        con.close()
    if conflicts := {s: sorted(v) for s, v in seen.items() if len(v) > 1}:
        raise SystemExit(f"[build_sector_daily] {len(conflicts)} 只股票落在多个 L2")
    for c in [c for c, v in boards.items() if not v["members"]]:
        _err("boards", f"L2 {c} {boards.pop(c)['name']} 无成分股")
    return boards, dict(seen)

def fetch_daily(codes_members: Sequence[str], days: int) -> Tuple[Dict[str, Dict[str, Tuple[float, Optional[float]]]], Dict[str, Any]]:
    from eltdx import Client  # noqa: PLC0415
    client = Client(timeout=15)
    try:
        full_of = {str(r.code): str(r.full_code) for r in client.codes.latest_stock_list() if str(getattr(r, "category", "")) == "a_share" and getattr(r, "full_code", None)}
        n_all_a, extra = len(full_of), sorted(c for c in codes_members if c not in full_of)
        for c in extra:
            full_of[c] = _u.code6_to_full(c)
        full_list = [full_of[c] for c in sorted(set(full_of) | set(codes_members))]
        raw = client.bars.get(full_list, period="day", count=int(days))
    finally:
        _u.close_client(client)
    code6_of, series, no_bar = {v: k for k, v in full_of.items()}, {}, []
    for full, page in raw.items():
        code6, one, prev_close = code6_of.get(str(full)) or str(full)[2:], {}, None
        for b in (getattr(page, "bars", None) or ()):
            amt, close = float(getattr(b, "amount", 0.0) or 0.0), float(getattr(b, "close", 0.0) or 0.0)
            base = (float(m) / 1000.0) if (m := getattr(b, "last_close_price_milli", None)) else prev_close
            one[str(b.time.date())] = (amt, (close / base - 1.0) if (base and base > 0 and close > 0) else None)
            if close > 0:
                prev_close = close
        (series.__setitem__(code6, one) if one else no_bar.append(code6))
    return series, {"all_a": n_all_a, "asked": len(full_list), "got": len(series), "no_bar": len(no_bar), "no_bar_sample": no_bar[:10], "extra": len(extra)}

def aggregate_boards(boards: Dict[str, Dict[str, Any]], series: Dict[str, Dict[str, Tuple[float, Optional[float]]]], days: int) -> Dict[str, Any]:
    amount, pnum, pden, miss = {c: {} for c in boards}, {c: {} for c in boards}, {c: {} for c in boards}, []
    for code, info in boards.items():
        a_c, n_c, d_c = amount[code], pnum[code], pden[code]
        for m in info["members"]:
            if not (one := series.get(m)):
                miss.append(m)
                continue
            for d, (amt, pct) in one.items():
                a_c[d] = a_c.get(d, 0.0) + amt
                if pct is not None and amt:
                    n_c[d], d_c[d] = n_c.get(d, 0.0) + amt * pct, d_c.get(d, 0.0) + amt
    if miss:
        _err("bars", f"{len(set(miss))} 只成分股无日线")
    dates = sorted({d for c in amount for d in amount[c]})[-days:]
    totals = {d: t for d in dates if (t := sum(amount[c].get(d, 0.0) for c in amount)) > 0}
    dates = [d for d in dates if d in totals]
    share = {(d, c): amount[c][d] / totals[d] for d in dates for c in amount if d in amount[c]}
    pct = {(d, c): pnum[c][d] / pden[c][d] * 100.0 for d in dates for c in amount if pden[c].get(d)}
    return {"amount": amount, "share": share, "pct": pct, "dates": dates, "totals": totals}

def build_rows(boards: Dict[str, Dict[str, Any]], agg: Dict[str, Any]) -> List[Tuple]:
    return _u.compute_share_rows(agg["dates"], agg["share"], agg["amount"], {c: v["name"] for c, v in boards.items()}, LEVEL)
def build_states(boards: Dict[str, Dict[str, Any]], agg: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    dates, pct = agg["dates"], agg["pct"]
    if not dates:
        return {}, ["无交易日"]
    target, out, problems = dates[-1], [], []
    for c in sorted(boards):
        own = [d for d in dates if (d, c) in pct]
        if not own or own[-1] != target:
            problems.append(f"{c} 在 {target} 无涨跌幅")
            continue
        idx, closes = INDEX_BASE, []
        for d in own:
            idx *= 1.0 + pct[(d, c)] / 100.0
            closes.append(idx)
        tail = closes[-MA_N:]
        if len(tail) < MIN_MA_BARS:
            problems.append(f"{c} 收盘仅 {len(tail)} 根")
            continue
        out.append({"code": c, "name": boards[c]["name"], "level": LEVEL, "date": target,
                    "state": "多" if closes[-1] > sum(tail) / len(tail) else "空", "pct": round(pct[(target, c)], 4)})
    return ({"date": target, "boards": out} if out else {}), problems

def verify_db(path: Path, latest: str) -> Dict[str, Any]:
    return _u.verify_sector_daily(path, level=LEVEL, latest=latest)
def _read_meta(path: Path) -> Dict[str, str]:
    if not path.is_file():
        return {}
    try:
        con = _u.ro_connect(path, row_factory=True)
        try:
            return {str(r["key"]): str(r["value"]) for r in con.execute("SELECT key,value FROM store_meta")}
        finally:
            con.close()
    except sqlite3.Error:
        return {}
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="build_sector_daily.py", description="板块份额日序 + 多空温度（同花顺板块成分合成）")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--panel-dir", {}), ("--days", {"type": int, "default": 60}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    if args.days < 1:
        return 2
    t0 = time.time()
    ERRORS.clear()
    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir, ths_db, amv_db = _u.resolve_path(args.panel_dir, data_dir / "panel"), data_dir / "ths_board.db", data_dir / "amv_board.db"
    boards = load_boards(ths_db)[0] if ths_db.is_file() else {}
    if not boards:
        _err("source", f"缺源或无 L2 板块：{ths_db}")
        return _u.report_errors(ERRORS, time.time() - t0, True, limit=40)
    try:
        series, fstats = fetch_daily(sorted({m for b in boards.values() for m in b["members"]}), args.days)
    except Exception as exc:  # noqa: BLE001
        _err("bars", f"取日线失败：{type(exc).__name__}: {exc}")
        return _u.report_errors(ERRORS, time.time() - t0, True, limit=40)
    agg = aggregate_boards(boards, series, args.days)
    dates = agg["dates"]
    if not series or not dates:
        _err("daily", "sector_daily 为空")
        return _u.report_errors(ERRORS, time.time() - t0, True, limit=40)
    latest, rows = dates[-1], build_rows(boards, agg)
    temp_doc, problems = build_states(boards, agg)
    for p in problems:
        _err("temp", p)
    if not temp_doc:
        return _u.report_errors(ERRORS, time.time() - t0, True, limit=40)
    old_meta = _read_meta(amv_db)
    init_date = (old_meta.get("init_date") if old_meta.get("board_source") == BOARD_SOURCE else "") or old_meta.get("init_date") or _u.now_iso()[:10]
    meta = {"board_source": BOARD_SOURCE, "caliber": CALIBER, "engine": ENGINE, "pct_caliber": PCT_CALIBER, "latest_date": latest, "init_date": init_date,
            "l2_boards": str(len(boards)), "first_date": dates[0], "days": str(len(dates)), "source": f"ths_board.db L2 成分 × eltdx 个股日线（{fstats['got']} 只）",
            "generator": "tools/data_sources/build_sector_daily.py", "built_at": _u.now_iso()}
    if not args.dry_run:
        write_amv_board(amv_db, rows, meta, level=LEVEL)
        write_sector_temp(panel_dir, temp_doc)
        v = verify_db(amv_db, latest)
        if v["err_d1"] >= 1e-9 or v["err_d5"] >= 1e-9 or (v["sum_dev_max"] is not None and v["sum_dev_max"] >= 1e-9):
            _err("verify", f"校验失败 d1={v['err_d1']:.3e} d5={v['err_d5']:.3e} dev={v['sum_dev_max']}")
    _u.log(f"[build_sector_daily] L2={len(boards)} rows={len(rows)}/{len(dates)}d temp={len(temp_doc['boards'])} dry_run={args.dry_run}")
    return _u.report_errors(ERRORS, time.time() - t0, False, limit=40)

if __name__ == "__main__":
    sys.exit(main())
