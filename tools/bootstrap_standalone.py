# -*- coding: utf-8 -*-
"""独立便携版冷启动与数据包绑定幂等自愈器（纯标准库顶层导入）。"""
from __future__ import annotations

import argparse
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WS_DEFAULT = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR_DEFAULT = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS_DEFAULT / "data")


def _nonempty(p: Path) -> bool:
    return p.is_file() and p.stat().st_size > 0


def _ro_fetchone(db_path: Path, sql: str, params: tuple = ()) -> Any:
    if not _nonempty(db_path):
        return None
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5.0)
        try:
            return con.execute(sql, params).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None


def is_production_workspace(ws_dir: Path) -> bool:
    ws = Path(ws_dir).expanduser().resolve()
    return (ws / "projects" / "panel-v2").is_dir() or (ws / "engine").is_dir()


def _migrate_sentiment_if_needed(data_dir: Path, log=print) -> bool:
    db_path = data_dir / "track_pool.db"
    if not _nonempty(db_path):
        return False
    con = sqlite3.connect(str(db_path), timeout=15.0)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sentiment'").fetchone():
            return False
        existing = {r[1] for r in con.execute("PRAGMA table_info(sentiment)")}
        from tools.data_sources import build_sentiment
        needed = [c for c, _ in build_sentiment._SENTIMENT_EXTRA_COLS if c not in existing]
        if not needed:
            return False
        build_sentiment.ensure_sentiment_schema(con)
        con.commit()
        log(f"[bootstrap] 已为 track_pool.db::sentiment 幂等补齐列：{', '.join(needed)}")
        return True
    finally:
        con.close()


def _table_has_rows(db_path: Path, table: str) -> bool:
    if not _ro_fetchone(db_path, "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)):
        return False
    return _ro_fetchone(db_path, f"SELECT 1 FROM {table} LIMIT 1") is not None


def _count_news_rows(news_db: Path) -> int:
    row = _ro_fetchone(news_db, "SELECT COUNT(*) FROM news_raw")
    return int(row[0]) if row else 0


def _heal_amv_board_if_needed(data_dir: Path, panel_dir: Path, log=print) -> List[str]:
    amv_db, ths_db, track_db = data_dir / "amv_board.db", data_dir / "ths_board.db", data_dir / "track_pool.db"
    amv_ok = _nonempty(amv_db)
    has_meta = amv_ok and _table_has_rows(amv_db, "sector_meta")
    has_total = amv_ok and _table_has_rows(amv_db, "daily_total")

    if (not amv_ok or not has_meta or not has_total) and (
        _table_has_rows(ths_db, "board") and _table_has_rows(track_db, "kline") and _table_has_rows(track_db, "float_anchor")
    ):
        try:
            from tools import amv_engine
            amv_engine.run_amv_pipeline(data_dir, panel_dir, with_all_a=False, log=log)
            log("[bootstrap] 已由本地 ths_board.db + track_pool.db 离线合成完整 amv_board.db")
            return ["amv_board_rebuilt_offline"]
        except Exception as exc:  # noqa: BLE001
            log(f"[bootstrap] amv_board.db 离线合成回退：{exc}")

    if not (amv_ok and _table_has_rows(amv_db, "sector_daily") and (not has_meta or not has_total)):
        return []

    from tools.amv.store import LEVEL_NUM_MAP, ensure_amv_schema, load_board_l1, write_sector_temp_from_db
    l1_map = load_board_l1(ths_db) if ths_db.is_file() else {}
    con = sqlite3.connect(str(amv_db), timeout=15.0)
    try:
        ensure_amv_schema(con)
        if not con.execute("SELECT 1 FROM sector_meta LIMIT 1").fetchone():
            seen, meta_rows, ord_by_lvl = set(), [], {}

            def _push(lvl_s: str, code_s: str, name_s: str, l1_v: Any, dflt: int) -> None:
                if (lvl_s, code_s) in seen:
                    return
                i = ord_by_lvl.get(lvl_s, 0)
                ord_by_lvl[lvl_s] = i + 1
                seen.add((lvl_s, code_s))
                meta_rows.append((lvl_s, code_s, name_s, l1_v, 0, 0, LEVEL_NUM_MAP.get(lvl_s, dflt), i))

            for lvl, code, name in con.execute("SELECT DISTINCT level, code, name FROM sector_daily ORDER BY level, code"):
                _push(str(lvl), str(code), str(name or code), l1_map.get(str(code)), 2)
            if ths_db.is_file():
                try:
                    tcon = sqlite3.connect(f"file:{ths_db.as_posix()}?mode=ro", uri=True, timeout=5.0)
                    try:
                        for tbl, lvl_s in (("concept", "CONCEPT"), ("broad_index", "INDEX")):
                            if tcon.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                                for code, name in tcon.execute(f"SELECT code, name FROM {tbl} ORDER BY code"):
                                    _push(lvl_s, str(code), str(name or code), None, 4)
                    finally:
                        tcon.close()
                except sqlite3.Error:
                    pass
            if meta_rows:
                con.executemany(
                    "INSERT OR REPLACE INTO sector_meta(level, code, name, l1, exclude, is_unmap, level_num, ord) VALUES(?,?,?,?,?,?,?,?)",
                    meta_rows,
                )
        if not con.execute("SELECT 1 FROM daily_total LIMIT 1").fetchone():
            tot_rows = con.execute("SELECT date, SUM(amv) FROM sector_daily WHERE level='L2' GROUP BY date ORDER BY date").fetchall()
            if tot_rows:
                con.executemany("INSERT OR REPLACE INTO daily_total(date, total) VALUES(?, ?)", [(str(d), float(t or 0.0)) for d, t in tot_rows])
        con.commit()
    finally:
        con.close()

    if not (panel_dir / "sector_temp_latest.json").is_file():
        try:
            write_sector_temp_from_db(amv_db, panel_dir)
        except Exception:  # noqa: BLE001
            pass
    log("[bootstrap] 已为 2 表 amv_board.db 幂等补齐 sector_meta / daily_total 及完整 9 表结构")
    return ["amv_board_schema_healed"]


def _run_tool_subprocess(
    script_rel: str, args: Sequence[str], *, ws_dir: Path, data_dir: Path, timeout_s: float = 120.0, log=print,
) -> bool:
    script = ROOT / script_rel
    if not script.is_file():
        return False
    env = {
        **os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT),
        "PANEL_V2_WS": str(ws_dir), "PANEL_V2_DATA_DIR": str(data_dir),
        "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2"), "PANEL_V2_PAPER_DIR": str(data_dir / "panel_v2" / "paper"),
    }
    try:
        r = subprocess.run(
            [sys.executable, "-X", "utf8", str(script), *args],
            cwd=str(ROOT), env=env, timeout=timeout_s, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r.returncode != 0:
            log(f"[bootstrap] {script_rel} 返回 {r.returncode}（已降级继续）")
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] {script_rel} 异常（已降级继续）：{exc}")
        return False


def _resolve_dirs(ws_dir: Path, data_dir: Path, panel_dir: Optional[Path]) -> tuple[Path, Path, Path]:
    ws, ddir = Path(ws_dir).expanduser().resolve(), Path(data_dir).expanduser().resolve()
    return ws, ddir, (Path(panel_dir).expanduser().resolve() if panel_dir else ddir / "panel")


def bootstrap_offline(
    ws_dir: Path, data_dir: Path, panel_dir: Optional[Path] = None, *, force_standalone: bool = False, log=print,
) -> Dict[str, Any]:
    """Phase 1：纯本地毫秒/秒级自愈，零公网请求，绝不覆盖用户既有文件。"""
    t0 = time.perf_counter()
    ws, ddir, pdir = _resolve_dirs(ws_dir, data_dir, panel_dir)
    if not force_standalone and is_production_workspace(ws):
        return {"ok": True, "skipped": "production_workspace", "actions": []}

    ddir.mkdir(parents=True, exist_ok=True)
    pdir.mkdir(parents=True, exist_ok=True)
    actions: List[str] = []

    def _safe(label: str, fn) -> None:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            log(f"[bootstrap] {label} 自愈跳过：{exc}")

    _safe("sentiment", lambda: actions.append("sentiment_schema_migrated") if _migrate_sentiment_if_needed(ddir, log=log) else None)
    _safe("amv_board", lambda: actions.extend(_heal_amv_board_if_needed(ddir, pdir, log=log)))

    def _heal_news() -> None:
        from tools.data_sources import build_news
        build_news.install_news_ingest_shim(ws, log=log)
        build_news.ensure_event_ledger_dir(ws)
        if not _nonempty(ddir / "news" / "news.db"):
            build_news.build_news_db(ws, ddir, pdir, offline=True, install_shim=True, log=log)
            actions.append("news_db_init_offline")
    _safe("news", _heal_news)

    if not _nonempty(ws / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"):
        def _heal_peg() -> None:
            from tools import build_valuation_peg
            build_valuation_peg.build_valuation_html(ws, ddir, offline=True, log=log)
            actions.append("valuation_peg_offline")
        _safe("valuation", _heal_peg)

    def _heal_docs() -> None:
        from tools import seed_starter_docs
        if seed_starter_docs.seed_concept_docs(ws, ddir, pdir, log=log):
            actions.append("starter_concept_doc")
        if seed_starter_docs.seed_review_doc(ws, ddir, pdir, log=log):
            actions.append("starter_review_doc")
    _safe("starter_docs", _heal_docs)

    panic_json = pdir / "panic_breadth.json"
    if not _nonempty(panic_json) and _nonempty(ddir / "track_pool.db"):
        if _run_tool_subprocess("tools/data_sources/build_panic_breadth.py", ["--data-dir", str(ddir), "--out", str(panic_json), "--backfill"], ws_dir=ws, data_dir=ddir, timeout_s=45.0, log=log):
            actions.append("panic_breadth_backfill")

    def _heal_ops() -> None:
        from tools import build_ops_snapshot
        build_ops_snapshot.build_ops_snapshot(ws, ddir, pdir, log=log)
        actions.append("ops_snapshot")
    _safe("ops_snapshot", _heal_ops)

    elapsed = round(time.perf_counter() - t0, 2)
    log(f"[bootstrap] Phase 1 本地自愈完成（{elapsed}s）：{actions}")
    return {"ok": True, "phase": "offline", "elapsed_s": elapsed, "actions": actions}


def bootstrap_enrich(
    ws_dir: Path, data_dir: Path, panel_dir: Optional[Path] = None, *, force_standalone: bool = False, log=print,
) -> Dict[str, Any]:
    """Phase 2：后台按需补齐缺失的联网派生快照（仅补缺失项，已存在即跳过）。"""
    t0 = time.perf_counter()
    ws, ddir, pdir = _resolve_dirs(ws_dir, data_dir, panel_dir)
    if not force_standalone and is_production_workspace(ws):
        return {"ok": True, "skipped": "production_workspace", "actions": []}

    actions: List[str] = []
    thm_dir, pc_dir = ddir / "panel_v2" / "thermometer", ddir / "panel_v2" / "perfect_chart"

    def _step(cond: bool, script: str, args: Sequence[str], timeout_s: float, tag: Optional[str] = None) -> bool:
        if cond and _run_tool_subprocess(script, args, ws_dir=ws, data_dir=ddir, timeout_s=timeout_s, log=log):
            if tag:
                actions.append(tag)
            return True
        return False

    names_ok = _step(not (ddir / "stock_names.json").is_file(), "tools/common/build_stock_names.py", ["--data-dir", str(ddir)], 60.0, "stock_names")
    _step(not (pdir / "etf_snapshot_latest.json").is_file(), "tools/data_sources/build_etf_snapshot.py", ["--data-dir", str(ddir), "--panel-dir", str(pdir)], 60.0, "etf_snapshot")
    _step(any(not _nonempty(thm_dir / fn) for fn in ("index_880008_series.json", "margin_market_series.json", "dragon_market_series.json")), "tools/market_temp/refresh_thermometer_snapshots.py", ["--data-dir", str(ddir), "--only-missing"], 120.0, "thermometer_snapshots")
    _step(not (pdir / "daxiao_latest.json").is_file(), "tools/daxiao/jzz_build.py", ["--data-dir", str(ddir), "--panel-dir", str(pdir), "--fast"], 90.0, "daxiao_fast")
    _step((ddir / "amv_board.db").is_file() and any(not (pdir / f).is_file() for f in ("amv_live.json", "intraday.json", "panic_intraday.json")), "tools/live_collector.py", ["--data-dir", str(ddir), "--panel-dir", str(pdir), "--once"], 60.0, "live_once")
    _step(_count_news_rows(ddir / "news" / "news.db") <= 2, "tools/data_sources/build_news.py", ["--ws", str(ws), "--data-dir", str(ddir), "--panel-dir", str(pdir), "--install-shim"], 45.0, "news_online")
    _step(names_ok, "tools/build_valuation_peg.py", ["--ws", str(ws), "--data-dir", str(ddir)], 45.0)
    _step(not _nonempty(pc_dir / "latest.json") and _table_has_rows(ddir / "track_pool.db", "kline") and (ROOT / "tools" / "perfect_chart_engine.py").is_file(), "tools/perfect_chart_engine.py", ["--data-dir", str(ddir), "--out-dir", str(pc_dir)], 120.0, "perfect_chart")

    if actions:
        try:
            from tools import build_ops_snapshot
            build_ops_snapshot.build_ops_snapshot(ws, ddir, pdir, log=log)
        except Exception:  # noqa: BLE001
            pass

    elapsed = round(time.perf_counter() - t0, 2)
    log(f"[bootstrap] Phase 2 联机补齐完成（{elapsed}s）：{actions}")
    return {"ok": True, "phase": "enrich", "elapsed_s": elapsed, "actions": actions}


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="独立便携版冷启动幂等底座自愈器")
    ap.add_argument("--ws", default=str(WS_DEFAULT))
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT))
    ap.add_argument("--panel-dir", default=None)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--enrich", action="store_true")
    ap.add_argument("--force-standalone", action="store_true")
    args = ap.parse_args(argv)
    ws, ddir, pdir = _resolve_dirs(Path(args.ws), Path(args.data_dir), Path(args.panel_dir) if args.panel_dir else None)
    bootstrap_offline(ws, ddir, pdir, force_standalone=args.force_standalone)
    if args.enrich and not args.offline:
        bootstrap_enrich(ws, ddir, pdir, force_standalone=args.force_standalone)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
