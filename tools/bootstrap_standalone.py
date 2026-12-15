# -*- coding: utf-8 -*-
"""tools/bootstrap_standalone.py · 独立便携版冷启动与数据包绑定幂等自愈器（纯标准库顶层导入）。

设计目的：
  当新用户下载 BattlePanel-Portable-win64.zip 后，无论选择「绑定已有数据包目录」、
  「提前把 data/ 放入同目录」还是「命令行 start_panel.py 启动」，本脚本在 <1.5 秒内
  以非破坏性、幂等方式完成底座自愈，确保全部 19 插件首屏零 500/503：

  Phase 1（--offline，默认必跑，零公网请求，毫秒~秒级）：
    1. 若 data/track_pool.db 含 sentiment 表，幂等补齐 zt_ever 等 6 列（兼容老库原地升级）；
    2. 安装便携版快讯垫片（projects/news-events，兼容跨盘 data/）+ 事件台账目录 + 缺 news.db 时初始化 6 表；
    3. 缺 peg_dashboard.html 时离线生成估值看板；
    4. 独立检查概念总表与每日复盘目录，缺则按真实数据生成首跑引导 MD（绝不覆盖用户既有文档）；
    5. 缺 panic_breadth.json 且 track_pool.db 非空时，纯本地库回填恐慌广度；
    6. 生成/补齐 ops_status.json 及轻量底座 JSON（watchlist / focus_levels / dashboard / alert_todo）。

  Phase 2（--enrich，后台静默异步执行，按需补齐缺失的联网快照）：
    1. 缺 stock_names.json → build_stock_names.py；
    2. 缺 etf_snapshot_latest.json → build_etf_snapshot.py；
    3. 缺 thermometer/index_880008_series.json → index_880008_daily.py；
    4. 缺 daxiao_latest.json → jzz_build.py --fast；
    5. amv_board.db 存在且缺 amv_live.json / intraday.json → live_collector.py --once；
    6. news.db 有效条数 <= 2 → build_news.py 联机刷新一次，并最后刷一次 ops_status.json。
"""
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


def is_production_workspace(ws_dir: Path) -> bool:
    """生产主仓特征：含 projects/panel-v2 或 engine 目录，独立自愈器严格跳过不动。"""
    ws = Path(ws_dir).expanduser().resolve()
    return (ws / "projects" / "panel-v2").is_dir() or (ws / "engine").is_dir()


def _migrate_sentiment_if_needed(data_dir: Path, log=print) -> bool:
    db_path = data_dir / "track_pool.db"
    if not db_path.is_file() or db_path.stat().st_size <= 0:
        return False
    con = sqlite3.connect(str(db_path), timeout=15.0)
    try:
        row = con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sentiment'"
        ).fetchone()
        if not row:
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
    if not db_path.is_file() or db_path.stat().st_size <= 0:
        return False
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=5.0)
        try:
            exists = con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                return False
            row = con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            return row is not None
        finally:
            con.close()
    except sqlite3.Error:
        return False


def _heal_amv_board_if_needed(data_dir: Path, panel_dir: Path, log=print) -> List[str]:
    """幂等自愈 amv_board.db（绝不在空 data/ 目录伪造 0 行空库）：
    1) 若已有 ths_board.db + track_pool.db（含 kline 与 float_anchor）但缺 amv_board.db（或缺核心表），
       纯本地离线运行 amv_engine 合成完整 9 表 amv_board.db 与三件套 JSON；
    2) 若 amv_board.db 已存在但仅有 build_boards.py 写的 2 张表（sector_daily + store_meta），
       幂等补齐全部 9 表并回填 sector_meta / daily_total 及 sector_temp_latest.json。
    """
    amv_db = data_dir / "amv_board.db"
    ths_db = data_dir / "ths_board.db"
    track_db = data_dir / "track_pool.db"
    actions: List[str] = []

    amv_exists = amv_db.is_file() and amv_db.stat().st_size > 0
    amv_has_meta = amv_exists and _table_has_rows(amv_db, "sector_meta")
    amv_has_total = amv_exists and _table_has_rows(amv_db, "daily_total")

    # 情形 A：上游 ths_board.db + track_pool.db 就绪，但缺 amv_board.db 或缺核心表 → 纯本地离线重建完整 AMV
    if (not amv_exists or not amv_has_meta or not amv_has_total) and (
        _table_has_rows(ths_db, "board")
        and _table_has_rows(track_db, "kline")
        and _table_has_rows(track_db, "float_anchor")
    ):
        try:
            from tools import amv_engine
            amv_engine.run_amv_pipeline(data_dir, panel_dir, with_all_a=False, log=log)
            actions.append("amv_board_rebuilt_offline")
            log("[bootstrap] 已由本地 ths_board.db + track_pool.db 离线合成完整 amv_board.db")
            return actions
        except Exception as exc:  # noqa: BLE001
            log(f"[bootstrap] amv_board.db 离线合成回退：{exc}")

    # 情形 B：amv_board.db 已存在且含 sector_daily（如仅跑过 build_boards.py 的 2 表库）→ 补齐 9 表与目录元数据
    if amv_exists and _table_has_rows(amv_db, "sector_daily") and (not amv_has_meta or not amv_has_total):
        from tools.amv.store import LEVEL_NUM_MAP, ensure_amv_schema, load_board_l1, write_sector_temp_from_db

        l1_map = load_board_l1(ths_db) if ths_db.is_file() else {}
        con = sqlite3.connect(str(amv_db), timeout=15.0)
        try:
            ensure_amv_schema(con)
            if not con.execute("SELECT 1 FROM sector_meta LIMIT 1").fetchone():
                seen_meta = set()
                meta_rows = []
                ord_by_lvl: Dict[str, int] = {}
                for lvl, code, name in con.execute(
                    "SELECT DISTINCT level, code, name FROM sector_daily ORDER BY level, code"
                ).fetchall():
                    lvl_s, code_s, name_s = str(lvl), str(code), str(name or code)
                    ord_i = ord_by_lvl.get(lvl_s, 0)
                    ord_by_lvl[lvl_s] = ord_i + 1
                    seen_meta.add((lvl_s, code_s))
                    meta_rows.append((
                        lvl_s, code_s, name_s, l1_map.get(code_s),
                        0, 0, LEVEL_NUM_MAP.get(lvl_s, 2), ord_i,
                    ))
                if ths_db.is_file():
                    try:
                        tcon = sqlite3.connect(f"file:{ths_db.as_posix()}?mode=ro", uri=True, timeout=5.0)
                        try:
                            for tbl, lvl_s in (("concept", "CONCEPT"), ("broad_index", "INDEX")):
                                if tcon.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                                    for code, name in tcon.execute(f"SELECT code, name FROM {tbl} ORDER BY code").fetchall():
                                        code_s = str(code)
                                        if (lvl_s, code_s) in seen_meta:
                                            continue
                                        ord_i = ord_by_lvl.get(lvl_s, 0)
                                        ord_by_lvl[lvl_s] = ord_i + 1
                                        seen_meta.add((lvl_s, code_s))
                                        meta_rows.append((
                                            lvl_s, code_s, str(name or code_s), None,
                                            0, 0, LEVEL_NUM_MAP.get(lvl_s, 4), ord_i,
                                        ))
                        finally:
                            tcon.close()
                    except sqlite3.Error:
                        pass
                if meta_rows:
                    con.executemany(
                        "INSERT OR REPLACE INTO sector_meta"
                        "(level, code, name, l1, exclude, is_unmap, level_num, ord)"
                        " VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                        meta_rows,
                    )
            if not con.execute("SELECT 1 FROM daily_total LIMIT 1").fetchone():
                tot_rows = con.execute(
                    "SELECT date, SUM(amv) FROM sector_daily WHERE level='L2' GROUP BY date ORDER BY date"
                ).fetchall()
                if tot_rows:
                    con.executemany(
                        "INSERT OR REPLACE INTO daily_total(date, total) VALUES(?, ?)",
                        [(str(d), float(t or 0.0)) for d, t in tot_rows],
                    )
            con.commit()
        finally:
            con.close()

        if not (panel_dir / "sector_temp_latest.json").is_file():
            try:
                write_sector_temp_from_db(amv_db, panel_dir)
            except Exception:  # noqa: BLE001
                pass
        actions.append("amv_board_schema_healed")
        log("[bootstrap] 已为 2 表 amv_board.db 幂等补齐 sector_meta / daily_total 及完整 9 表结构")

    return actions


def _count_news_rows(news_db: Path) -> int:
    if not news_db.is_file() or news_db.stat().st_size <= 0:
        return 0
    try:
        con = sqlite3.connect(f"file:{news_db}?mode=ro", uri=True, timeout=5.0)
        try:
            row = con.execute("SELECT COUNT(*) FROM news_raw").fetchone()
            return int(row[0]) if row else 0
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return 0


def _run_tool_subprocess(
    script_rel: str,
    args: Sequence[str],
    *,
    ws_dir: Path,
    data_dir: Path,
    timeout_s: float = 120.0,
    log=print,
) -> bool:
    script = ROOT / script_rel
    if not script.is_file():
        return False
    env = os.environ.copy()
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(ROOT),
        "PANEL_V2_WS": str(ws_dir),
        "PANEL_V2_DATA_DIR": str(data_dir),
        "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2"),
        "PANEL_V2_PAPER_DIR": str(data_dir / "panel_v2" / "paper"),
    })
    cmd = [sys.executable, "-X", "utf8", str(script), *args]
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), env=env, timeout=timeout_s, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            log(f"[bootstrap] {script_rel} 返回 {r.returncode}（已降级继续）")
            return False
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] {script_rel} 异常（已降级继续）：{exc}")
        return False


def bootstrap_offline(
    ws_dir: Path,
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    force_standalone: bool = False,
    log=print,
) -> Dict[str, Any]:
    """Phase 1：纯本地毫秒/秒级自愈，零公网请求，绝不覆盖用户既有文件。"""
    t0 = time.perf_counter()
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")

    if not force_standalone and is_production_workspace(ws):
        return {"ok": True, "skipped": "production_workspace", "actions": []}

    ddir.mkdir(parents=True, exist_ok=True)
    pdir.mkdir(parents=True, exist_ok=True)
    actions: List[str] = []

    # 1. 老库 sentiment 表 6 列幂等迁移
    try:
        if _migrate_sentiment_if_needed(ddir, log=log):
            actions.append("sentiment_schema_migrated")
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] sentiment 迁移跳过：{exc}")

    # 1b. amv_board.db 离线合成（上游 ths_board+track_pool 就绪时）或 2 表补齐 9 表（绝不在空目录建空库）
    try:
        actions.extend(_heal_amv_board_if_needed(ddir, pdir, log=log))
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] amv_board 自愈跳过：{exc}")

    # 2. 便携版快讯垫片 + 事件台账 + 缺 news.db 时初始化 6 表
    try:
        from tools.data_sources import build_news
        build_news.install_news_ingest_shim(ws, log=log)
        build_news.ensure_event_ledger_dir(ws)
        news_db = ddir / "news" / "news.db"
        if not news_db.is_file() or news_db.stat().st_size <= 0:
            build_news.build_news_db(ws, ddir, pdir, offline=True, install_shim=True, log=log)
            actions.append("news_db_init_offline")
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] news 自愈跳过：{exc}")

    # 3. 缺 peg_dashboard.html 时离线生成估值雷达页
    peg_html = ws / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"
    if not peg_html.is_file() or peg_html.stat().st_size <= 0:
        try:
            from tools import build_valuation_peg
            build_valuation_peg.build_valuation_html(ws, ddir, offline=True, log=log)
            actions.append("valuation_peg_offline")
        except Exception as exc:  # noqa: BLE001
            log(f"[bootstrap] valuation 自愈跳过：{exc}")

    # 4. 独立检查概念总表与每日复盘首跑引导 MD（不覆盖用户已有文件）
    try:
        from tools import seed_starter_docs
        if seed_starter_docs.seed_concept_docs(ws, ddir, pdir, log=log):
            actions.append("starter_concept_doc")
        if seed_starter_docs.seed_review_doc(ws, ddir, pdir, log=log):
            actions.append("starter_review_doc")
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] starter_docs 自愈跳过：{exc}")

    # 5. 缺 panic_breadth.json 且本地 track_pool.db 非空时纯本地回填
    panic_json = pdir / "panic_breadth.json"
    track_db = ddir / "track_pool.db"
    if (not panic_json.is_file() or panic_json.stat().st_size <= 0) and track_db.is_file() and track_db.stat().st_size > 0:
        if _run_tool_subprocess(
            "tools/data_sources/build_panic_breadth.py",
            ["--data-dir", str(ddir), "--out", str(panic_json), "--backfill"],
            ws_dir=ws, data_dir=ddir, timeout_s=45.0, log=log,
        ):
            actions.append("panic_breadth_backfill")

    # 6. 补齐轻量底座与 ops_status.json
    try:
        from tools import build_ops_snapshot
        build_ops_snapshot.build_ops_snapshot(ws, ddir, pdir, log=log)
        actions.append("ops_snapshot")
    except Exception as exc:  # noqa: BLE001
        log(f"[bootstrap] ops_snapshot 自愈跳过：{exc}")

    elapsed = round(time.perf_counter() - t0, 2)
    log(f"[bootstrap] Phase 1 本地自愈完成（{elapsed}s）：{actions}")
    return {"ok": True, "phase": "offline", "elapsed_s": elapsed, "actions": actions}


def bootstrap_enrich(
    ws_dir: Path,
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    force_standalone: bool = False,
    log=print,
) -> Dict[str, Any]:
    """Phase 2：后台按需补齐缺失的联网派生快照（仅补缺失项，已存在即跳过）。"""
    t0 = time.perf_counter()
    ws = Path(ws_dir).expanduser().resolve()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")

    if not force_standalone and is_production_workspace(ws):
        return {"ok": True, "skipped": "production_workspace", "actions": []}

    actions: List[str] = []
    names_refreshed = False

    if not (ddir / "stock_names.json").is_file():
        if _run_tool_subprocess(
            "tools/common/build_stock_names.py",
            ["--data-dir", str(ddir)],
            ws_dir=ws, data_dir=ddir, timeout_s=60.0, log=log,
        ):
            actions.append("stock_names")
            names_refreshed = True

    if not (pdir / "etf_snapshot_latest.json").is_file():
        if _run_tool_subprocess(
            "tools/data_sources/build_etf_snapshot.py",
            ["--data-dir", str(ddir), "--panel-dir", str(pdir)],
            ws_dir=ws, data_dir=ddir, timeout_s=60.0, log=log,
        ):
            actions.append("etf_snapshot")

    thm_dir = ddir / "panel_v2" / "thermometer"
    thm_files = (
        "index_880008_series.json",
        "margin_market_series.json",
        "dragon_market_series.json",
    )
    if any(not (thm_dir / fn).is_file() or (thm_dir / fn).stat().st_size <= 0 for fn in thm_files):
        if _run_tool_subprocess(
            "tools/market_temp/refresh_thermometer_snapshots.py",
            ["--data-dir", str(ddir), "--only-missing"],
            ws_dir=ws, data_dir=ddir, timeout_s=120.0, log=log,
        ):
            actions.append("thermometer_snapshots")

    if not (pdir / "daxiao_latest.json").is_file():
        if _run_tool_subprocess(
            "tools/daxiao/jzz_build.py",
            ["--data-dir", str(ddir), "--panel-dir", str(pdir), "--fast"],
            ws_dir=ws, data_dir=ddir, timeout_s=90.0, log=log,
        ):
            actions.append("daxiao_fast")

    if (ddir / "amv_board.db").is_file() and (
        not (pdir / "amv_live.json").is_file()
        or not (pdir / "intraday.json").is_file()
        or not (pdir / "panic_intraday.json").is_file()
    ):
        if _run_tool_subprocess(
            "tools/live_collector.py",
            ["--data-dir", str(ddir), "--panel-dir", str(pdir), "--once"],
            ws_dir=ws, data_dir=ddir, timeout_s=60.0, log=log,
        ):
            actions.append("live_once")

    if _count_news_rows(ddir / "news" / "news.db") <= 2:
        if _run_tool_subprocess(
            "tools/data_sources/build_news.py",
            ["--ws", str(ws), "--data-dir", str(ddir), "--panel-dir", str(pdir), "--install-shim"],
            ws_dir=ws, data_dir=ddir, timeout_s=45.0, log=log,
        ):
            actions.append("news_online")

    if names_refreshed:
        _run_tool_subprocess(
            "tools/build_valuation_peg.py",
            ["--ws", str(ws), "--data-dir", str(ddir)],
            ws_dir=ws, data_dir=ddir, timeout_s=45.0, log=log,
        )

    pc_latest = ddir / "panel_v2" / "perfect_chart" / "latest.json"
    if (
        (not pc_latest.is_file() or pc_latest.stat().st_size <= 0)
        and _table_has_rows(ddir / "track_pool.db", "kline")
        and (ROOT / "tools" / "perfect_chart_engine.py").is_file()
    ):
        if _run_tool_subprocess(
            "tools/perfect_chart_engine.py",
            ["--data-dir", str(ddir), "--out-dir", str(ddir / "panel_v2" / "perfect_chart")],
            ws_dir=ws, data_dir=ddir, timeout_s=120.0, log=log,
        ):
            actions.append("perfect_chart")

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
    ap.add_argument("--ws", default=str(WS_DEFAULT), help="工作区根目录")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--panel-dir", default=None, help="面板目录（默认 <data-dir>/panel）")
    ap.add_argument("--offline", action="store_true", help="仅执行 Phase 1 本地毫秒/秒级自愈")
    ap.add_argument("--enrich", action="store_true", help="执行 Phase 1 后继续执行 Phase 2 缺失联网快照补齐")
    ap.add_argument("--force-standalone", action="store_true", help="跳过生产仓目录特征检测（仅用于隔离单测）")
    args = ap.parse_args(argv)

    ws = Path(args.ws).expanduser().resolve()
    ddir = Path(args.data_dir).expanduser().resolve()
    pdir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (ddir / "panel")

    bootstrap_offline(ws, ddir, pdir, force_standalone=args.force_standalone)
    if args.enrich and not args.offline:
        bootstrap_enrich(ws, ddir, pdir, force_standalone=args.force_standalone)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
