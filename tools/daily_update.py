# -*- coding: utf-8 -*-
"""panel-v2 每日数据更新调度层（串行编排、计时与汇总，不含算法）。"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools._common import ROOT, default_ws, fmt_d10, now_str, read_json, resolve_path, ro_connect, utf8_stdout  # noqa: E402

WS = default_ws()
DEFAULT_DATA_DIR, DEFAULT_POOL_DIR, _T = WS / "data", WS / "夏天-activity" / "工具" / "xiaoshi_cache", ROOT / "tools"
_STEP_SPECS: Tuple[Tuple[str, str, str, Tuple[str, ...]], ...] = (
    ("stock_names", "common/build_stock_names.py", "全 A 个股与 ETF 中文名称表（stock_names.json）", ("names",)),
    ("boards", "data_sources/build_boards.py", "板块骨架（清单 / 成分 / 初始份额）", ("board", "b")),
    ("kline", "data_sources/build_kline.py", "全 A 不复权日线 + 流通股本（track_pool.db）", ("klines", "k")),
    ("amv", "amv_engine.py", "AMV v9 活跃市值引擎 + 三件套 + 全 A 880008", ("amv_engine", "fupan_all_a")),
    ("mainline", "mainline_engine.py", "0AMV 主线雷达 v3（缺 numpy/pandas 回退降级版）", ("ml",)),
    ("sentiment", "data_sources/build_sentiment.py", "涨停池 + 情绪 + 两市成交额 + 全市场梯队", ("senti", "s", "sector_ladder")),
    ("panic", "data_sources/build_panic_breadth.py", "恐慌广度（panic_breadth.json）", ("panic_breadth",)),
    ("hcl", "data_sources/build_hcl.py", "HCL 高切低行业离散度（hcl_latest.json）", ("hcl_latest",)),
    ("index880008", "market_temp/index_880008_daily.py", "温度计·全A指数 880008 日序列", ("880008", "all_a", "thermometer")),
    ("margin_market", "market_temp/margin_market_daily.py", "温度计·全市场两融日序列（eltdx F10，公开免 Key）", ("margin",)),
    ("dragon_market", "market_temp/dragon_market_daily.py", "温度计·龙虎榜日汇总（东财公开数据中心，免 Key）", ("dragon",)),
    ("score", "score_engine.py", "个股 v6 六维正交打分 + DNA R3 + 纯量价完美图", ("scores",)),
    ("selection", "selection_engine.py", "盘后选股快照（selection_engine.py）", ("sel",)),
    ("etf_snapshot", "data_sources/build_etf_snapshot.py", "ETF 日度快照（etf_snapshot_latest.json）", ("etf",)),
    ("etf_minute", "data_sources/build_etf_minute.py", "ETF 5 分钟共振检测（etf_minute_flow_latest.json）", ("etf_min",)),
    ("six", "review/review_six_build.py", "六格生成器", ("review", "review_six", "review_six_build")),
    ("live", "live_collector.py", "盘中指数/广度/板块轨迹快照（live_collector.py --once）", ("intraday",)),
    ("valuation", "build_valuation_peg.py", "PEG 与核心标的估值雷达（peg_dashboard.html）", ("peg",)),
    ("daxiao", "daxiao/jzz_build.py", "大霄观测指数与宏观快照（默认 --fast）", ("jzz",)),
    ("news", "data_sources/build_news.py", "快讯事件库采集与便携垫片（news.db）", ()),
    ("starter_docs", "seed_starter_docs.py", "概念追踪与每日复盘首跑引导种子", ("docs",)),
    ("ops_snap", "build_ops_snapshot.py", "后台状态监控快照（ops_status.json）", ("ops",)),
)
SCRIPTS = {
    **{s[0]: _T / s[1] for s in _STEP_SPECS},
    "sector": _T / "data_sources/build_sector_daily.py", "boards_ths": _T / "data_sources/build_boards_ths.py",
    "mainline_v3": _T / "mainline_v3.py",
    "score_v6": _T / "stock_score_engine.py", "perfect_chart": _T / "perfect_chart_engine.py",
}
STEPS: Tuple[str, ...] = tuple(s[0] for s in _STEP_SPECS)
STEP_TITLE = {**{s[0]: s[2] for s in _STEP_SPECS}, "sector": "板块份额合成（THS 源专用）"}
SKIP_ALIAS = {**{a: s[0] for s in _STEP_SPECS for a in (s[0], *s[3])}, **{a: "sector" for a in ("sector", "sectors", "share")}}
OK, DEGRADED, SKIPPED, FAILED, DRY = "OK", "降级", "跳过", "失败", "DRY"
REQUIRED = {s: (s in {"boards", "sector", "six"}) for s in (*STEPS, "sector")}
_COLOR_ON = False


def _clr(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR_ON else s


def _has_np_pd() -> bool:
    return bool(importlib.util.find_spec("numpy") and importlib.util.find_spec("pandas"))


def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in str(s))


def _pad(s: str, width: int) -> str:
    return str(s) + " " * max(0, width - _w(s))


def _fmt_secs(sec: float) -> str:
    return f"{sec:.1f}s" if sec < 60 else f"{int(sec // 60)}m{sec % 60:04.1f}s"


def _rel(path: Path) -> str:
    for base in (ROOT, WS):
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except (ValueError, OSError):
            continue
    return path.as_posix()


def _ro_query(db: Path, sql: str, params: Sequence[Any] = ()) -> Optional[Any]:
    if not db.is_file():
        return None
    try:
        con = ro_connect(db, timeout=2.0)
        try:
            row = con.execute(sql, params).fetchone()
            return row[0] if row else None
        finally:
            con.close()
    except sqlite3.Error:
        return None


def _store_meta(db: Path, key: str) -> Optional[str]:
    val = _ro_query(db, "SELECT value FROM store_meta WHERE key=?", (key,))
    return None if val is None else str(val)


def _key_probe(key_file: Optional[str]) -> Tuple[bool, str]:
    if (os.environ.get("HITHINK_KEY") or "").strip():
        return True, "环境变量 HITHINK_KEY 已设置"
    if key_file:
        p = Path(key_file).expanduser()
        return (True, f"凭据文件就位：{p}") if (p.is_file() and p.stat().st_size > 0) else (False, f"凭据文件不可用：{p}")
    return False, "没有 HITHINK_KEY，也没给 --ths-key-file"


def _board_count(data_dir: Path, src: str) -> Optional[int]:
    if src != "ths" and (meta := _store_meta(data_dir / "amv_board.db", "l2_boards")):
        try:
            return int(float(meta))
        except ValueError:
            pass
    n = _ro_query(data_dir / "ths_board.db", "SELECT count(*) FROM board WHERE sw_level=2")
    return int(n) if n else None


def _sector_ok(data_dir: Path, panel_dir: Path, date: str) -> Tuple[bool, str]:
    if not date:
        return False, "份额步没能确定目标交易日（store_meta.latest_date 为空）"
    if not _ro_query(data_dir / "amv_board.db", "SELECT count(*) FROM sector_daily WHERE date=? AND level='L2'", (date,)):
        return False, f"缺份额序列：amv_board.db::sector_daily 没有 {date} 的 L2 行"
    doc = read_json(panel_dir / "sector_temp_latest.json")
    if not isinstance(doc, dict):
        return False, f"缺或读不出 {panel_dir / 'sector_temp_latest.json'}"
    return (True, "") if str(doc.get("date")) == date else (False, f"sector_temp_latest.json 日期={doc.get('date')} ≠ 目标日 {date}")


def _resolve_board_source(pref: str, key_file: Optional[str]) -> Tuple[str, str, str]:
    has_key, key_why = _key_probe(key_file)
    script_ok = SCRIPTS["boards_ths"].is_file()
    if pref == "eltdx":
        return "eltdx", "按 --board-source eltdx 指定（不查同花顺）", ""
    if pref == "ths":
        if not script_ok or not has_key:
            why = key_why if script_ok else f"{SCRIPTS['boards_ths']} 不存在"
            raise SystemExit(f"[daily_update] --board-source ths 做不到：{why}。")
        return "ths", f"THS（同花顺，90 个板块口径）· {key_why}", ""
    if not script_ok:
        return "eltdx", "eltdx（同花顺脚本尚未就位，自动回落）", "同花顺脚本不存在 → 用 eltdx 板块"
    if not has_key:
        return "eltdx", "eltdx（无同花顺凭据，自动回落）", "本次用 eltdx 板块（128 个），与同花顺口径（90 个）不同"
    return "ths", f"THS（同花顺，90 个板块口径）· {key_why}", ""


@dataclass
class Step:
    name: str
    cmd: List[str]
    elapsed: float = 0.0
    exit_code: Optional[int] = None
    status: str = ""
    note: str = ""
    products: List[Path] = field(default_factory=list)


def _run_step(step: Step, log_path: Optional[Path], timeout: float, quiet: bool) -> None:
    t0, killed, proc, log_fh = time.perf_counter(), threading.Event(), None, None
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}

    def _kill() -> None:
        killed.set()
        if proc is not None:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass

    timer = threading.Timer(timeout, _kill) if timeout > 0 else None
    if timer:
        timer.daemon = True
        timer.start()
    try:
        proc = subprocess.Popen(step.cmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1)
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_fh = log_path.open("a", encoding="utf-8")
                log_fh.write(f"\n===== {step.name} · {now_str()} · {' '.join(step.cmd)}\n")
            except OSError as exc:
                print(f"    ⚠ 日志写不了（{exc}），本步不落日志文件", flush=True)
        for line in (proc.stdout or ()):
            line = line.rstrip("\r\n")
            if not quiet:
                print("    │ " + line, flush=True)
            if log_fh is not None:
                log_fh.write(line + "\n")
        step.exit_code = proc.wait()
    finally:
        if timer:
            timer.cancel()
        if log_fh is not None:
            log_fh.close()
        step.elapsed = time.perf_counter() - t0
    if killed.is_set():
        step.exit_code, step.note = -1, f"超时（>{int(timeout)}s）已强杀"


def _board_label(data_dir: Path, src: str, skipped: bool) -> str:
    n = _board_count(data_dir, src or "eltdx")
    if skipped:
        return f"沿用库 · {n} 个" if n else "沿用库 · 板块数未知"
    tag, fallback = ("THS", "90") if src == "ths" else ("eltdx", "128")
    return f"{tag} · {n} 个" if n else f"{tag} · {fallback}（待落库确认）"


def _cmd_for(step: str, py: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path,
             caliber_note: Optional[str], board_src: str = "eltdx", key_file: Optional[str] = None, with_daxiao_full: bool = False) -> List[str]:
    ws_dir = resolve_path(os.environ.get("PANEL_V2_WS"), data_dir.parent)
    d_a, dp_a = ["--data-dir", str(data_dir)], ["--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
    common, wdp, date_opt, asof_opt = [*dp_a, "--pool-dir", str(pool_dir)], ["--ws", str(ws_dir), *dp_a], (["--date", date] if date else []), (["--asof", date] if date else [])
    if step == "boards":
        return ([py, str(SCRIPTS["boards_ths"]), *d_a, *(["--key-file", str(Path(key_file).expanduser())] if key_file else [])] if board_src == "ths" else [py, str(SCRIPTS["boards"]), *d_a, "--out-panel", str(panel_dir)])
    if step == "mainline":
        out = str(panel_dir / "amv_mainline_v3_latest.json")
        return [py, str(SCRIPTS["mainline_v3"]), *d_a, "--out", out, *asof_opt] if SCRIPTS["mainline_v3"].is_file() and _has_np_pd() else [py, str(SCRIPTS["mainline"]), *d_a, "--out", out]
    if step == "score":
        out = str(data_dir / "panel_v2" / "score")
        return [py, str(SCRIPTS["score_v6"]), *dp_a, "--out", out, *asof_opt] if SCRIPTS["score_v6"].is_file() and _has_np_pd() else [py, str(SCRIPTS["score"]), *d_a, "--out", out]
    if step == "index880008":
        return [py, str(SCRIPTS["index880008"]), *d_a, "--out", str(data_dir / "panel_v2/thermometer/index_880008_series.json")]
    pdoc = read_json(panel_dir / "panic_breadth.json")
    pmode = "--append" if (isinstance(pdoc, dict) and len(pdoc.get("series") or []) >= 30) else "--backfill"
    return {
        "stock_names": [py, str(SCRIPTS["stock_names"]), *d_a], "sector": [py, str(SCRIPTS["sector"]), *dp_a],
        "kline": [py, str(SCRIPTS["kline"]), *d_a], "amv": [py, str(SCRIPTS["amv"]), *dp_a, *date_opt],
        "sentiment": [py, str(SCRIPTS["sentiment"]), *date_opt, *common], "panic": [py, str(SCRIPTS["panic"]), *d_a, "--out", str(panel_dir / "panic_breadth.json"), pmode],
        "hcl": [py, str(SCRIPTS["hcl"]), *d_a, *date_opt], "daxiao": [py, str(SCRIPTS["daxiao"]), *d_a, *([] if with_daxiao_full else ["--fast"])],
        "margin_market": [py, str(SCRIPTS["margin_market"]), *d_a], "dragon_market": [py, str(SCRIPTS["dragon_market"]), *d_a],
        "selection": [py, str(SCRIPTS["selection"]), *dp_a, *date_opt], "etf_snapshot": [py, str(SCRIPTS["etf_snapshot"]), *dp_a],
        "etf_minute": [py, str(SCRIPTS["etf_minute"]), *dp_a, *date_opt],
        "live": [py, str(SCRIPTS["live"]), *dp_a, "--once"], "valuation": [py, str(SCRIPTS["valuation"]), "--ws", str(ws_dir), *d_a],
        "news": [py, str(SCRIPTS["news"]), *wdp, "--install-shim"], "starter_docs": [py, str(SCRIPTS["starter_docs"]), *wdp], "ops_snap": [py, str(SCRIPTS["ops_snap"]), *wdp],
    }.get(step) or [py, str(SCRIPTS["six"]), *date_opt, *common, "--allow-degraded", *(["--caliber-note", caliber_note] if caliber_note else [])]


def _products(step: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path) -> List[Path]:
    d8, ws_dir, thm = (date.replace("-", "") if date else "YYYYMMDD"), resolve_path(os.environ.get("PANEL_V2_WS"), data_dir.parent), data_dir / "panel_v2/thermometer"
    return {
        "stock_names": [data_dir / "stock_names.json"], "boards": [data_dir / "ths_board.db", data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json"],
        "sector": [data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json"], "kline": [data_dir / "track_pool.db"],
        "amv": [data_dir / "amv_board.db", *(panel_dir / f for f in ("sector_temp_latest.json", "amv_regime_latest.json", "amv_breadth_latest.json", "position_cap_latest.json", "all_a_latest.json"))],
        "sentiment": [pool_dir / f"hithink_{d8}_limitup.json", panel_dir / f"sector_ladder_{d8}.json", data_dir / "track_pool.db", data_dir / "ths_index.db"],
        "panic": [panel_dir / "panic_breadth.json"], "hcl": [data_dir / "hcl_latest.json"],
        "index880008": [thm / "index_880008_series.json"],
        "margin_market": [thm / "margin_market_series.json"],
        "dragon_market": [thm / "dragon_market_series.json"],
        "daxiao": [data_dir / "panel_v2/daxiao/daxiao_latest.json"], "mainline": [panel_dir / "amv_mainline_v3_latest.json"],
        "score": [data_dir / "panel_v2/score/latest.json", *([data_dir / "panel_v2/perfect_chart/latest.json"] if SCRIPTS["perfect_chart"].is_file() else [])],
        "selection": [panel_dir / "selection_latest.json"], "etf_snapshot": [panel_dir / "etf_snapshot_latest.json"],
        "etf_minute": [panel_dir / f"etf_minute_flow_{d8}.json", panel_dir / "etf_minute_flow_latest.json"],
        "live": [panel_dir / f for f in ("amv_live.json", "intraday.json", "amv_live_sector_track.json")],
        "valuation": [ws_dir / "夏天-activity/工具/peg/output/peg_dashboard.html"], "news": [data_dir / "news/news.db"],
        "starter_docs": [ws_dir / "夏天-activity/概念追踪/概念与催化总表.md"], "ops_snap": [panel_dir / "ops_status.json"],
    }.get(step, [panel_dir / f"review_six_cells_{d8}.json", panel_dir / "review_six_cells_latest.json"])


def _six_hits(path: Path) -> str:
    if not isinstance(doc := read_json(path), dict):
        return "六格产物读不出（命中数不可得）"
    cells = doc.get("cells") or []
    parts = [f"格{i}={c.get('n_matched') if c.get('n_matched') is not None else len(c.get('matched') or [])}" for i, c in enumerate(cells[:5], 1)]
    c6, deg = (cells[5] if len(cells) > 5 else {}), ((doc.get("meta") or {}).get("degraded") or [])
    return " ".join(parts) + f" · HHI={c6.get('hhi')}（涨停 {c6.get('total_limitup')} 家）" + (f" · 降级源 {len(deg)} 项" if deg else "")


def _print_summary(results: Sequence[Step], date: str, data_dir: Path, panel_dir: Path, pool_dir: Path, dry_run: bool, log_path: Optional[Path], board_label: str = "—") -> None:
    head, rows = ("步骤", "状态", "耗时", "板块源", "产物路径", "备注"), []
    for r in results:
        prods = [p for p in r.products if p.exists()]
        prod = "—" if r.status == SKIPPED else (_rel(_products(r.name, date, data_dir, panel_dir, pool_dir)[0]) if dry_run else ("（无产物）" if not prods else _rel(prods[0]) + (f" 等 {len(prods)} 个" if len(prods) > 1 else "")))
        rows.append((r.name, r.status, _fmt_secs(r.elapsed) if not dry_run else "—", board_label if r.name == "boards" else "—", prod, r.note))
    widths = [max(_w(head[i]), max((_w(row[i]) for row in rows), default=0)) for i in range(6)]
    print("== 汇总 ==\n" + "  ".join(_pad(head[i], widths[i]) for i in range(6)).rstrip() + "\n" + "  ".join("-" * widths[i] for i in range(6)))
    for row in rows:
        cells = [_pad(row[i], widths[i]) for i in range(6)]
        if row[1] in (DEGRADED, FAILED):
            cells[1] = _clr("33" if row[1] == DEGRADED else "31", _pad("[降级]" if row[1] == DEGRADED else row[1], widths[1]))
        print(("  ".join(cells)).rstrip())
    print(f"\n总耗时 {_fmt_secs(sum(r.elapsed for r in results))} · 步骤 {sum(r.status == OK for r in results)}/{len(results)} 成功 · 板块源 {board_label}")
    if log_path is not None:
        print(f"运行日志：{log_path}")
    if date:
        print(f"目标交易日：{date}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    global _COLOR_ON
    ap = argparse.ArgumentParser(prog="daily_update.py", description="panel-v2 每日数据更新调度器")
    for flag, kw in (("--date", {}), ("--data-dir", {"default": str(DEFAULT_DATA_DIR)}), ("--panel-dir", {}), ("--pool-dir", {}), ("--only", {"default": ""}), ("--skip", {"default": ""}),
                     ("--with-daxiao", {"action": "store_true"}), ("--with-mainline", {"action": "store_true"}), ("--board-source", {"choices": ("auto", "ths", "eltdx"), "default": "auto"}),
                     ("--ths-key-file", {}), ("--caliber-note", {}), ("--dry-run", {"action": "store_true"}), ("--python", {"default": sys.executable}),
                     ("--timeout", {"type": float, "default": 1800.0}), ("--quiet", {"action": "store_true"}), ("--log-dir", {})):
        ap.add_argument(flag, **kw)
    args = ap.parse_args(list(argv) if argv is not None else None)
    if not sys.stdout.isatty():
        utf8_stdout()
    _COLOR_ON = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    date_arg = fmt_d10(args.date) if args.date else ""
    if args.date and not date_arg:
        print(f"[daily_update] 日期格式不认识：{args.date!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
        return 2
    data_dir = resolve_path(args.data_dir, DEFAULT_DATA_DIR)
    panel_dir = resolve_path(args.panel_dir, data_dir / "panel")
    pool_dir = resolve_path(args.pool_dir, DEFAULT_POOL_DIR if data_dir == DEFAULT_DATA_DIR.resolve() else data_dir / "pool")
    log_dir, only, skip = resolve_path(args.log_dir, data_dir / "logs"), [], []
    for flag_name, raw_val, target_list in (("--only", args.only, only), ("--skip", args.skip, skip)):
        for raw in (x.strip().lower() for x in re.split(r"[,，\s]+", raw_val or "") if x.strip()):
            if raw not in SKIP_ALIAS:
                print(f"[daily_update] 不认识的 {flag_name} 名：{raw!r}（可选 {', '.join(STEPS)}）")
                return 2
            if SKIP_ALIAS[raw] not in target_list:
                target_list.append(SKIP_ALIAS[raw])

    boards_db = data_dir / "amv_board.db"
    caliber_note, date = args.caliber_note, date_arg or fmt_d10(_store_meta(boards_db, "latest_date"))
    if "boards" in skip and (not boards_db.is_file() or (not date and "sentiment" not in skip and "six" not in skip)):
        print(_clr("31", f"[daily_update] --skip boards 但 {boards_db} 不存在或无可用日期。"))
        return 1
    py = args.python
    if "boards" in skip:
        board_src, board_src_note, board_warn = "", "boards 已跳过（沿用现有板块库）", ""
    else:
        try:
            board_src, board_src_note, board_warn = _resolve_board_source(args.board_source, args.ths_key_file)
        except SystemExit as exc:
            print(_clr("31", str(exc)))
            return 2
    if board_warn:
        print(_clr("33", f"[板块源] ⚠ {board_warn}"))
    print(f"panel-v2 每日更新 · {now_str()} | data={data_dir} | 板块源={board_src_note} | 日期={date or '待定'}\n")

    active_steps = list(STEPS) + (["daxiao"] if args.with_daxiao and "daxiao" not in STEPS else [])
    if only:
        active_steps = [s for s in active_steps if s in only]
    log_path, results, blocked = (None if args.dry_run else (log_dir / f"daily_update_{datetime.now():%Y%m%d_%H%M%S}.log")), [], ""
    try:
        for i, name in enumerate(active_steps, 1):
            print(f"[{i}/{len(active_steps)}] {name} · {STEP_TITLE[name]}")
            if name in skip or (name == "sector" and board_src == "eltdx" and "boards" not in skip):
                results.append(Step(name, [], status=SKIPPED, note="--skip" if name in skip else "eltdx 源已由 boards 写入份额"))
                continue
            if args.dry_run:
                cmd = _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note, board_src, args.ths_key_file, bool(args.with_daxiao))
                print("    cmd:", " ".join(f'"{c}"' if " " in c else c for c in cmd))
                for p in _products(name, date, data_dir, panel_dir, pool_dir):
                    mt = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S") if p.exists() else ""
                    print(f"    out: {_rel(p)} ({'更新 ' + mt if mt else '新建'})")
                results.append(Step(name, [], status=DRY))
                continue
            if blocked or (name == "six" and not date):
                results.append(Step(name, [], status=SKIPPED if blocked else FAILED, note=f"前置失败：{blocked}" if blocked else "没有目标交易日"))
                blocked = blocked or "six"
                continue

            step = Step(name, _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note, board_src, args.ths_key_file, bool(args.with_daxiao)))
            _run_step(step, log_path, args.timeout, args.quiet)
            step.products = _products(name, date, data_dir, panel_dir, pool_dir)
            if name in ("boards", "sector"):
                if step.exit_code != 0:
                    step.status, step.note, blocked = FAILED, step.note or f"退出码 {step.exit_code}", name
                else:
                    step.status, new_latest = OK, fmt_d10(_store_meta(boards_db, "latest_date"))
                    if not date_arg and new_latest:
                        date = new_latest
                    elif name == "boards" and date_arg and new_latest and new_latest != date_arg:
                        step.note = f"落库最新 {new_latest} ≠ 目标 {date_arg}"
                    caliber_note = caliber_note or _store_meta(boards_db, "caliber") or None
                    ok, why = ((bool(_ro_query(data_dir / "ths_board.db", "SELECT count(*) FROM board WHERE sw_level=2")), "THS 清单没落库（ths_board.db 无 sw_level=2）") if (name == "boards" and board_src == "ths") else _sector_ok(data_dir, panel_dir, date or new_latest))
                    if not ok:
                        step.status, step.note, blocked = FAILED, why, name
            elif name == "amv":
                used_fb = False
                if step.exit_code != 0 and board_src == "ths" and (data_dir / "ths_board.db").is_file() and not _ro_query(boards_db, "SELECT count(*) FROM sector_daily WHERE level='L2'") and SCRIPTS["sector"].is_file():
                    fb = Step("sector", [py, str(SCRIPTS["sector"]), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)])
                    _run_step(fb, log_path, args.timeout, args.quiet)
                    step.elapsed, used_fb = step.elapsed + fb.elapsed, fb.exit_code == 0
                if not _ro_query(boards_db, "SELECT count(*) FROM sector_daily WHERE level='L2'"):
                    step.status, blocked, step.note = FAILED, "amv", (step.note or f"退出码 {step.exit_code}") + " · 核心库 amv_board.db 未生成"
                else:
                    if not date_arg and (nl := fmt_d10(_store_meta(boards_db, "latest_date"))):
                        date = nl
                    if not args.caliber_note and (cal := _store_meta(boards_db, "caliber")):
                        caliber_note = cal
                    step.status = OK if step.exit_code == 0 else DEGRADED
                    if step.exit_code != 0:
                        step.note = (step.note or f"退出码 {step.exit_code}") + (" · 已由 THS 成分份额兜底合成" if used_fb else " · 沿用已有份额口径继续")
            elif name == "six":
                step.status = OK if step.exit_code == 0 else FAILED
                step.note = _six_hits(panel_dir / f"review_six_cells_{date.replace('-', '')}.json") if step.exit_code == 0 else (step.note or f"退出码 {step.exit_code}")
            else:
                step.status = OK if step.exit_code == 0 else DEGRADED
                if step.exit_code != 0:
                    step.note = (step.note or f"退出码 {step.exit_code}") + " · 可选步降级，主链继续"
                if name == "score" and SCRIPTS["perfect_chart"].is_file() and _has_np_pd():
                    pc = Step("perfect_chart", [py, str(SCRIPTS["perfect_chart"]), "--data-dir", str(data_dir), "--out-dir", str(data_dir / "panel_v2/perfect_chart"), *(["--date", date] if date else [])])
                    _run_step(pc, log_path, args.timeout, args.quiet)
                    step.elapsed += pc.elapsed
                    if pc.exit_code != 0:
                        step.note = (step.note + "；" if step.note else "") + f"完美图子步降级({pc.note or f'退出码 {pc.exit_code}'})"
            print(f"    → {step.status}  {_fmt_secs(step.elapsed)}  {step.note}\n", flush=True)
            results.append(step)
    except KeyboardInterrupt:
        print("\n[daily_update] 收到中断，已停止。")
        return 130

    board_lbl = f"{board_src or 'eltdx'} · 未落库" if any(r.name == "boards" and r.status == FAILED for r in results) else _board_label(data_dir, board_src, "boards" in skip)
    _print_summary(results, date, data_dir, panel_dir, pool_dir, args.dry_run, log_path, board_lbl)
    if args.dry_run:
        return 0
    if failed_req := [r for r in results if r.status == FAILED and (REQUIRED[r.name] or r.name == "amv")]:
        print(_clr("31", f"退出码 1：必需步失败（{', '.join(r.name for r in failed_req)}）"))
        return 1
    degraded = [r for r in results if r.status == DEGRADED]
    print(_clr("33", f"退出码 0（含降级：{', '.join(r.name for r in degraded)}）") if degraded else "退出码 0：完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
