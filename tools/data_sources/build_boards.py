# -*- coding: utf-8 -*-
"""板块骨架取数 · 板块清单 / 成分 / 板块日线（源：eltdx 通达信 7709）。"""
from __future__ import annotations

import argparse, collections, os, sys, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR_DEFAULT = _u.ROOT, _u.default_ws(), _u.default_data_dir()
BOARD_CACHE = DATA_DIR_DEFAULT / ".eltdx_cache"
THS_DDL, AMV_DDL = _u.THS_BOARD_DDL, _u.AMV_BOARD_DDL
write_amv_board, write_sector_temp = _u.write_amv_board, _u.write_sector_temp
L2_INDEX_PREFIX, MATCH_BARS, MATCH_ERR_MAX, MIN_MATCH_DAYS, SW_LEVEL_L2, LEVEL = "881", 3, 1e-4, 2, 2, "L2"
BROAD_INDEX_CODES: Tuple[Tuple[str, str], ...] = (("000300", "sh"), ("000905", "sh"), ("000852", "sh"), ("000016", "sh"), ("000688", "sh"), ("399001", "sz"), ("399006", "sz"), ("399005", "sz"))
CALIBER, ENGINE = "成交额份额（eltdx 板块成交额）", "turnover_share v1（非 AMV）"
ERRORS: List[Dict[str, str]] = []
MISSED_GROUPS: List[Tuple[str, int]] = []

def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    print(f"  [err:{stage}] {msg}")
def ensure_board_cache(client, cache_dir: Path) -> Optional[Path]:
    cfg = cache_dir / "tdxhy.cfg"
    if cfg.is_file() and cfg.stat().st_size > 0:
        return cfg
    try:
        client.helpers.board_quotes(category="概念")
    except Exception as exc:  # noqa: BLE001
        _err("cache", f"触发下载失败：{type(exc).__name__}: {exc}")
    if not (cfg.is_file() and cfg.stat().st_size > 0):
        try:
            payload = client.resources.download_file("tdxhy.cfg")
            if isinstance(payload, (bytes, bytearray)) and payload:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cfg.write_bytes(bytes(payload))
        except Exception as exc:  # noqa: BLE001
            _err("cache", f"下载 tdxhy.cfg 失败：{type(exc).__name__}")
    return cfg if cfg.is_file() and cfg.stat().st_size > 0 else None

def fetch_board_universe(client) -> Dict[str, Any]:
    out: Dict[str, Any] = {"concepts": [], "styles": [], "industries": {}, "prepared_date": None}
    for cat in ("全部", "概念", "风格", "二级行业", "一级行业", "880行业"):
        try:
            tbl = client.helpers.board_quotes(category=cat)
            if cat == "全部":
                out["prepared_date"], out["all_count"] = str(tbl.prepared_date), tbl.count
            elif cat in ("概念", "风格"):
                out["concepts" if cat == "概念" else "styles"] = [{"code": r.code, "name": r.name} for r in tbl.rows]
            else:
                out["industries"][cat] = tbl.count
        except Exception as exc:  # noqa: BLE001
            if cat in ("二级行业", "一级行业", "880行业"):
                out["industries"][cat] = f"ERR {type(exc).__name__}"
            else:
                _err("quotes", f"board_quotes({cat}) 失败：{type(exc).__name__}")
    return out

def fetch_index_names(client) -> Dict[str, str]:
    names: Dict[str, str] = {}
    for mkt in ("sh", "sz", "bj"):
        try:
            for row in client.codes.indices(mkt):
                names.setdefault(str(row.code), str(row.name))
        except Exception as exc:  # noqa: BLE001
            _err("index", f"codes.indices({mkt}) 失败：{type(exc).__name__}")
    return names
def fetch_stock_universe(client) -> Tuple[set, Dict[str, str], Dict[str, str]]:
    try:
        pick = [r for r in client.codes.latest_stock_list() if str(getattr(r, "category", "")) == "a_share"]
    except Exception as exc:  # noqa: BLE001
        _err("universe", f"latest_stock_list 失败：{type(exc).__name__}")
        return set(), {}, {}
    return ({str(r.code) for r in pick}, {str(r.code): str(r.name) for r in pick},
            {str(r.code): str(r.full_code) for r in pick if getattr(r, "full_code", None)})

def fetch_bars(client, codes: Sequence[str], count: int, label: str, full_map: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    if not codes:
        return {}
    try:
        raw = client.bars.get([(full_map or {}).get(c) or _u.code6_to_full(c, allow_index=True) for c in codes], period="day", count=count)
    except Exception as exc:  # noqa: BLE001
        _err("bars", f"{label} 取日线失败：{type(exc).__name__}")
        return {}
    return {fc[2:]: list(page.bars) for fc, page in raw.items() if int(getattr(page, "count", 0) or 0)}
def load_groups(cfg: Path, universe: set) -> Dict[str, List[str]]:
    groups: Dict[str, List[str]] = collections.defaultdict(list)
    for line in cfg.read_text(encoding="gbk", errors="replace").splitlines():
        parts = line.split("|")
        if len(parts) >= 6:
            stock, xcode = parts[1].strip(), parts[5].strip()
            if len(stock) == 6 and stock.isdigit() and xcode and (not universe or stock in universe):
                groups[xcode[:5]].append(stock)
    return {k: sorted(set(v)) for k, v in groups.items() if v}

def match_l2(groups: Dict[str, List[str]], board_bars: Dict[str, List[Any]], stock_amt: Dict[str, Dict[str, float]]) -> Tuple[Dict[str, Tuple[str, float]], Dict[str, float]]:
    board_amt = {c: {str(b.time.date()): float(b.amount or 0.0) for b in bars} for c, bars in board_bars.items()}
    dates = sorted({d for s in board_amt.values() for d in s})[-MATCH_BARS:]
    if not dates:
        return {}, {}
    group_amt = {}
    for key, members in groups.items():
        tot: Dict[str, float] = collections.defaultdict(float)
        for m in members:
            for d, a in stock_amt.get(m, {}).items():
                tot[d] += a
        if tot:
            group_amt[key] = dict(tot)
    pairs = sorted((sum(errs) / len(errs), key, code) for key, tot in group_amt.items() for code, series in board_amt.items()
                   if len(errs := [abs(series[d] - tot[d]) / tot[d] for d in dates if d in series and tot.get(d)]) >= MIN_MATCH_DAYS)
    matched, used = {}, set()
    for err, key, code in pairs:
        if err > MATCH_ERR_MAX:
            break
        if key not in used and code not in matched:
            used.add(key)
            matched[code] = (key, err)
    if missed := sorted(set(group_amt) - used):
        MISSED_GROUPS[:] = [(k, len(groups[k])) for k in missed]
        _err("match", f"{len(missed)} 个行业分组未配对")
    return matched, {c: e for c, (_, e) in matched.items()}

def fetch_concept_members(client, concepts: Sequence[Dict[str, str]], universe: set) -> Tuple[Dict[str, List[str]], Dict[str, str]]:
    members, names = {}, {c["code"]: c["name"] for c in concepts}
    for row in concepts:
        code = row["code"]
        try:
            stocks = getattr(client.helpers.board_member_quotes(code), "raw_members", ()) or ()
        except Exception as exc:  # noqa: BLE001
            _err("concept", f"{code} 成分失败：{type(exc).__name__}")
            continue
        got = [str(it.get("code", "")) if isinstance(it, dict) else str(it) for it in stocks]
        members[code] = sorted({c for c in got if len(c) == 6 and c.isdigit() and (not universe or c in universe)})
    return members, names

def fetch_broad(client, index_names: Dict[str, str], universe: set) -> Tuple[List[Dict[str, Any]], Dict[str, List[str]]]:
    rows, members, fails = [], {}, 0
    try:
        client.f10.timeout = 6.0
    except Exception:  # noqa: BLE001
        pass
    for code, _ in BROAD_INDEX_CODES:
        if not (name := index_names.get(code)):
            continue
        stocks, last_exc = [], None
        if fails < 3:
            for _ in (1, 2):
                try:
                    tbl = client.helpers.index_members(code)
                    stocks = [str(s) for s in (getattr(tbl, "codes", ()) or ())] or [str(getattr(r, "code", "")) for r in (getattr(tbl, "rows", ()) or ())]
                    last_exc = None
                    break
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    time.sleep(0.8)
            fails = (fails + 1) if last_exc is not None else 0
            if last_exc is not None:
                _err("broad", f"宽基 {code} 成分失败：{type(last_exc).__name__}")
        kept = sorted({s for s in stocks if len(s) == 6 and s.isdigit() and (not universe or s in universe)})
        rows.append({"code": code, "name": name, "n_members": len(kept)})
        members[code] = kept
    return rows, members

def compute_sector_daily(l2_bars: Dict[str, List[Any]], names: Dict[str, str], days: int) -> Tuple[List[Tuple], str]:
    series = {c: {str(b.time.date()): float(b.amount or 0.0) for b in bars} for c, bars in l2_bars.items()}
    dates = sorted({d for s in series.values() for d in s})[-days:]
    totals = {d: t for d in dates if (t := sum(series[c][d] for c in series if d in series[c])) > 0}
    dates = [d for d in dates if d in totals]
    if not dates:
        return [], ""
    shares = {(d, c): series[c][d] / totals[d] for d in dates for c in series if d in series[c]}
    return _u.compute_share_rows(dates, shares, series, names, LEVEL), dates[-1]
def verify_d1(db_path: Path) -> float:
    v = _u.verify_sector_daily(db_path, level=LEVEL)
    return max(v["err_d1"], v["err_d5"], v["err_d20"])
def build_sector_temp(l2_bars: Dict[str, List[Any]], names: Dict[str, str], date: str) -> Tuple[Dict[str, Any], List[str]]:
    boards, problems = [], []
    for code, bars in sorted(l2_bars.items()):
        by_date = {str(b.time.date()): b for b in bars}
        if date not in by_date:
            problems.append(f"{code} 在 {date} 无日线")
            continue
        bar = by_date[date]
        close, prev = float(bar.close or 0.0), float(getattr(bar, "last_close_price_milli", 0) or 0) / 1000.0
        if prev <= 0 and (earlier := [d for d in by_date if d < date]):
            prev = float(by_date[max(earlier)].close or 0.0)
        closes = [float(b.close or 0.0) for b in bars if str(b.time.date()) <= date][-10:]
        if prev <= 0 or close <= 0 or len(closes) < 3:
            problems.append(f"{code} 昨收缺失或日线不足 3 根")
            continue
        boards.append({"code": code, "name": names.get(code, code), "level": LEVEL, "date": date,
                       "state": "多" if close > sum(closes) / len(closes) else "空", "pct": round((close / prev - 1.0) * 100.0, 4)})
    return ({"date": date, "boards": boards} if boards else {}), problems

def write_ths_board(path: Path, l2: Dict[str, Dict[str, Any]], l2_members: Dict[str, List[str]], concepts: Sequence[Dict[str, Any]], concept_members: Dict[str, List[str]], broad: Sequence[Dict[str, Any]], broad_members: Dict[str, List[str]], now: str) -> None:
    con = _u.open_db(path, wal=False, ddl=THS_DDL)
    try:
        for tbl, col, codes in (("board", "code", list(l2)), ("concept", "code", [c["code"] for c in concepts]), ("broad_index", "code", [b["code"] for b in broad]),
                                ("board_member", "board_code", list(l2_members)), ("concept_member", "concept_code", list(concept_members)), ("broad_index_member", "index_code", list(broad_members))):
            _u.delete_in(con, tbl, col, codes)
        _u.insert_ths_tables(con, [(c, r["name"], SW_LEVEL_L2, r["l1"], "tdxhy-x2", r["n_members"], now) for c, r in l2.items()], l2_members, concepts, concept_members, broad, broad_members, now)
        con.commit()
    finally:
        con.close()

def main(argv: Optional[Sequence[str]] = None) -> int:
    global BOARD_CACHE
    ap = argparse.ArgumentParser(description="板块骨架取数（eltdx 通达信）")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--out-panel", {}), ("--days", {"type": int, "default": 60}),
                    ("--dry-run", {"action": "store_true"}), ("--no-concepts", {"action": "store_true"}), ("--no-broad", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir, BOARD_CACHE, t0 = _u.resolve_path(args.out_panel, data_dir / "panel"), data_dir / ".eltdx_cache", time.time()
    from eltdx import Client, __version__ as eltdx_ver  # noqa: PLC0415
    os.environ.setdefault("ELTDX_BOARD_DATA_DIR", str(BOARD_CACHE))
    client = Client(timeout=15)
    try:
        cfg = ensure_board_cache(client, BOARD_CACHE)
        uni = fetch_board_universe(client) if cfg else {}
        universe, _, full_map = fetch_stock_universe(client) if cfg else (set(), {}, {})
        if not cfg or not universe:
            _err("init", "tdxhy.cfg 或 A 股清单不可用")
            return _u.report_errors(ERRORS, time.time() - t0, True)
        index_names = fetch_index_names(client)
        board_bars = fetch_bars(client, sorted(c for c in index_names if c.startswith(L2_INDEX_PREFIX)), args.days, "板块指数")
        stock_bars = fetch_bars(client, sorted(universe), MATCH_BARS, "个股", full_map=full_map)
        stock_amt = {c: {str(b.time.date()): float(b.amount or 0.0) for b in bars} for c, bars in stock_bars.items()}
        groups = load_groups(cfg, universe)
        matched, _ = match_l2(groups, board_bars, stock_amt)
        if not matched:
            _err("match", "L2 配对为空")
            return _u.report_errors(ERRORS, time.time() - t0, True)
        stock_to_boards: Dict[str, List[str]] = collections.defaultdict(list)
        l2_members = {c: list(groups[matched[c][0]]) for c in sorted(matched)}
        for c, ss in l2_members.items():
            for s in ss:
                stock_to_boards[s].append(c)
        conflicts = {s: v for s, v in stock_to_boards.items() if len(v) > 1}
        for stock, bds in sorted(conflicts.items()):
            for c in sorted(bds)[1:]:
                l2_members[c] = [s for s in l2_members[c] if s != stock]
        l2 = {c: {"name": index_names.get(c, c), "l1": matched[c][0][:3], "n_members": len(l2_members[c])} for c in sorted(matched)}
        concept_members, _ = ({}, {}) if args.no_concepts else fetch_concept_members(client, uni["concepts"], universe)
        concept_rows = [{"code": c["code"], "name": c["name"], "n_members": len(concept_members[c["code"]])} for c in uni["concepts"] if c["code"] in concept_members]
        broad_rows, broad_members = ([], {}) if args.no_broad else fetch_broad(client, index_names, universe)
        l2_bars = {c: board_bars[c] for c in l2 if c in board_bars}
        rows, latest_date = compute_sector_daily(l2_bars, {c: v["name"] for c, v in l2.items()}, args.days)
        if not rows or not latest_date:
            _err("daily", "sector_daily 为空")
            return _u.report_errors(ERRORS, time.time() - t0, True)
        dates = sorted({r[0] for r in rows})
        temp_doc, temp_problems = build_sector_temp(l2_bars, {c: v["name"] for c, v in l2.items()}, latest_date)
        for p in temp_problems:
            _err("temp", p)
        now = _u.now_iso()
        meta = {"caliber": CALIBER, "engine": ENGINE, "latest_date": latest_date, "init_date": now[:10], "first_date": dates[0], "l2_boards": str(len(l2)),
                "days": str(len(dates)), "source": f"eltdx {eltdx_ver}（通达信 7709）", "l2_rule": "881 板块指数 × tdxhy.cfg X4 分组，成交额逐日比对 1:1 匹配",
                "generator": "tools/data_sources/build_boards.py", "built_at": now}
        if not args.dry_run:
            write_ths_board(data_dir / "ths_board.db", l2, l2_members, concept_rows, concept_members, broad_rows, broad_members, now)
            write_amv_board(data_dir / "amv_board.db", rows, meta, level=LEVEL)
            if temp_doc:
                write_sector_temp(panel_dir, temp_doc)
            if conflicts:
                _u.write_json_atomic(data_dir / "panel" / "boards_conflicts.json", conflicts)
            if (worst := verify_d1(data_dir / "amv_board.db")) >= 1e-9:
                _err("verify", f"d1/d5 误差 ≥ 1e-9（{worst:.3e}）")
        _u.log(f"[build_boards] L2={len(l2)} 概念={len(concept_rows)} 宽基={len(broad_rows)} rows={len(rows)}/{len(dates)}d 最新={latest_date}")
        return _u.report_errors(ERRORS, time.time() - t0, False)
    finally:
        _u.close_client(client)

if __name__ == "__main__":
    sys.exit(main())
