# -*- coding: utf-8 -*-
"""panel-v2 每日数据更新调度层（只做串行编排、计时与汇总，不含算法）。"""
from __future__ import annotations

import argparse
import importlib.util
import json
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

ROOT = Path(__file__).resolve().parents[1]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DEFAULT_DATA_DIR = WS / "data"
DEFAULT_POOL_DIR = WS / "夏天-activity" / "工具" / "xiaoshi_cache"

_T = ROOT / "tools"
STOCK_NAMES_PY = _T / "common" / "build_stock_names.py"
BOARDS_PY = _T / "data_sources" / "build_boards.py"
SECTORS_PY = _T / "data_sources" / "build_sector_daily.py"
BOARDS_THS_PY = _T / "data_sources" / "build_boards_ths.py"
KLINE_PY = _T / "data_sources" / "build_kline.py"
AMV_PY = _T / "amv_engine.py"
SENTIMENT_PY = _T / "data_sources" / "build_sentiment.py"
PANIC_PY = _T / "data_sources" / "build_panic_breadth.py"
HCL_PY = _T / "data_sources" / "build_hcl.py"
INDEX_880008_PY = _T / "market_temp" / "index_880008_daily.py"
THERMO_SNAP_PY = _T / "market_temp" / "refresh_thermometer_snapshots.py"
SIX_PY = _T / "review" / "review_six_build.py"
DAXIAO_PY = _T / "daxiao" / "jzz_build.py"
MAINLINE_PY = _T / "mainline_engine.py"
MAINLINE_V3_PY = _T / "mainline_v3.py"
SCORE_PY = _T / "score_engine.py"
SCORE_V6_PY = _T / "stock_score_engine.py"
PERFECT_CHART_PY = _T / "perfect_chart_engine.py"
SELECTION_PY = _T / "selection_engine.py"
ETF_SNAP_PY = _T / "data_sources" / "build_etf_snapshot.py"
LIVE_PY = _T / "live_collector.py"
VALUATION_PY = _T / "build_valuation_peg.py"
NEWS_PY = _T / "data_sources" / "build_news.py"
STARTER_DOCS_PY = _T / "seed_starter_docs.py"
OPS_SNAP_PY = _T / "build_ops_snapshot.py"

STEPS: Tuple[str, ...] = (
    "stock_names", "boards", "kline", "amv", "mainline", "sentiment", "panic",
    "hcl", "index880008", "score", "selection", "etf_snapshot", "six",
    "live", "valuation", "daxiao", "news", "starter_docs", "ops_snap",
)
OPTIONAL_STEPS: Tuple[str, ...] = ()
STEP_TITLE = {
    "stock_names": "全 A 个股与 ETF 中文名称表（stock_names.json）",
    "boards": "板块骨架（清单 / 成分 / 初始份额）",
    "sector": "板块份额合成（THS 源专用）",
    "kline": "全 A 不复权日线 + 流通股本（track_pool.db）",
    "amv": "AMV v9 活跃市值引擎 + 三件套",
    "mainline": "0AMV 主线雷达 v3（缺 numpy/pandas 回退降级版）",
    "sentiment": "涨停池 + 情绪 + 两市成交额",
    "panic": "恐慌广度（panic_breadth.json）",
    "hcl": "HCL 高切低行业离散度（hcl_latest.json）",
    "index880008": "温度计轻快照（880008 + 两融 + 龙虎榜）",
    "score": "个股 v6 六维正交打分 + DNA R3 + 纯量价完美图",
    "selection": "盘后选股快照（selection_engine.py）",
    "etf_snapshot": "ETF 日度快照（etf_snapshot_latest.json）",
    "six": "六格生成器",
    "live": "盘中指数/广度/板块轨迹快照（live_collector.py --once）",
    "valuation": "PEG 与核心标的估值雷达（peg_dashboard.html）",
    "daxiao": "大霄观测指数与宏观快照（默认 --fast）",
    "news": "快讯事件库采集与便携垫片（news.db）",
    "starter_docs": "概念追踪与每日复盘首跑引导种子",
    "ops_snap": "后台状态监控快照（ops_status.json）",
}
SKIP_ALIAS = {
    "stock_names": "stock_names", "names": "stock_names",
    "boards": "boards", "board": "boards", "b": "boards",
    "sector": "sector", "sectors": "sector", "share": "sector",
    "kline": "kline", "klines": "kline", "k": "kline",
    "amv": "amv", "amv_engine": "amv",
    "mainline": "mainline", "ml": "mainline",
    "sentiment": "sentiment", "senti": "sentiment", "s": "sentiment",
    "panic": "panic", "panic_breadth": "panic",
    "hcl": "hcl", "hcl_latest": "hcl",
    "index880008": "index880008", "880008": "index880008", "all_a": "index880008",
    "thermometer": "index880008", "margin": "index880008", "dragon": "index880008",
    "score": "score", "scores": "score",
    "selection": "selection", "sel": "selection",
    "etf_snapshot": "etf_snapshot", "etf": "etf_snapshot",
    "six": "six", "review": "six", "review_six": "six", "review_six_build": "six",
    "live": "live", "intraday": "live",
    "valuation": "valuation", "peg": "valuation",
    "daxiao": "daxiao", "jzz": "daxiao",
    "news": "news",
    "starter_docs": "starter_docs", "docs": "starter_docs",
    "ops_snap": "ops_snap", "ops": "ops_snap",
}
OK, DEGRADED, SKIPPED, FAILED, DRY = "OK", "降级", "跳过", "失败", "DRY"
REQUIRED = {s: (s in {"boards", "sector", "six"}) for s in (*STEPS, "sector")}


def _has_np_pd() -> bool:
    return bool(importlib.util.find_spec("numpy") and importlib.util.find_spec("pandas"))


class _Color:
    on = False

    @classmethod
    def _wrap(cls, code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if cls.on else s

    @classmethod
    def yellow(cls, s: str) -> str: return cls._wrap("33", s)
    @classmethod
    def red(cls, s: str) -> str: return cls._wrap("31", s)
    @classmethod
    def dim(cls, s: str) -> str: return cls._wrap("2", s)


def _w(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in str(s))


def _pad(s: str, width: int) -> str:
    return str(s) + " " * max(0, width - _w(s))


def _safe_norm_date(raw: Optional[str]) -> str:
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", str(raw or "").strip())
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def _norm_date(raw: Optional[str]) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    res = _safe_norm_date(s)
    if not res:
        raise SystemExit(f"[daily_update] 日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return res


def _date8(day: str) -> str:
    return day.replace("-", "")


def _fmt_secs(sec: float) -> str:
    return f"{sec:.1f}s" if sec < 60 else f"{int(sec // 60)}m{sec % 60:04.1f}s"


def _mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return "—"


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
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=2.0)
        try:
            row = con.execute(sql, params).fetchone()
        finally:
            con.close()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def _store_meta(db: Path, key: str) -> Optional[str]:
    val = _ro_query(db, "select value from store_meta where key=?", (key,))
    return None if val is None else str(val)


def _key_probe(key_file: Optional[str]) -> Tuple[bool, str]:
    if (os.environ.get("HITHINK_KEY") or "").strip():
        return True, "环境变量 HITHINK_KEY 已设置"
    if key_file:
        p = Path(key_file).expanduser()
        try:
            ok = p.is_file() and p.stat().st_size > 0
        except OSError:
            ok = False
        return (True, f"凭据文件就位：{p}") if ok else (False, f"凭据文件不可用：{p}（不存在或为空）")
    return False, "没有 HITHINK_KEY，也没给 --ths-key-file"


def _board_count(data_dir: Path, src: str) -> Optional[int]:
    if src != "ths":
        meta = _store_meta(data_dir / "amv_board.db", "l2_boards")
        if meta:
            try:
                return int(float(meta))
            except ValueError:
                pass
    n = _ro_query(data_dir / "ths_board.db", "select count(*) from board where sw_level=2")
    return int(n) if n else None


def _sector_ok(data_dir: Path, panel_dir: Path, date: str) -> Tuple[bool, str]:
    if not date:
        return False, "份额步没能确定目标交易日（store_meta.latest_date 为空）"
    if not _ro_query(data_dir / "amv_board.db", "select count(*) from sector_daily where date=? and level='L2'", (date,)):
        return False, f"缺份额序列：amv_board.db::sector_daily 没有 {date} 的 L2 行"
    temp = panel_dir / "sector_temp_latest.json"
    if not temp.is_file():
        return False, f"缺 {temp}"
    try:
        d = json.loads(temp.read_text(encoding="utf-8")).get("date")
    except (OSError, ValueError):
        return False, f"{temp} 读不出或不是 JSON"
    return (True, "") if str(d) == date else (False, f"sector_temp_latest.json 日期={d} ≠ 目标日 {date}")


def _board_series_ok(data_dir: Path, panel_dir: Path, date: str, src: str, since: float = 0.0) -> Tuple[bool, str]:
    if src == "ths":
        n = _ro_query(data_dir / "ths_board.db", "select count(*) from board where sw_level=2")
        return (True, "") if n else (False, "THS 清单没落库（ths_board.db 里没有 sw_level=2 的行）")
    return _sector_ok(data_dir, panel_dir, date) if date else (False, "板块库没给出最新交易日（store_meta.latest_date 为空）")


def _resolve_board_source(pref: str, key_file: Optional[str]) -> Tuple[str, str, str]:
    has_key, key_why = _key_probe(key_file)
    script_ok = BOARDS_THS_PY.is_file()
    if pref == "eltdx":
        return "eltdx", "按 --board-source eltdx 指定（不查同花顺）", ""
    if pref == "ths":
        if not script_ok:
            raise SystemExit(f"[daily_update] --board-source ths 做不到：{BOARDS_THS_PY} 不存在。")
        if not has_key:
            raise SystemExit(f"[daily_update] --board-source ths 做不到：{key_why}。")
        return "ths", f"THS（同花顺，90 个板块口径）· {key_why}", ""
    if not script_ok:
        return "eltdx", "eltdx（同花顺脚本尚未就位，自动回落）", f"同花顺取数脚本尚未就位（{BOARDS_THS_PY.name} 不存在）→ 用 eltdx 板块"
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
    t0 = time.perf_counter()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    killed = threading.Event()
    proc: Optional[subprocess.Popen] = None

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
    log_fh = None
    try:
        proc = subprocess.Popen(step.cmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1)
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_fh = log_path.open("a", encoding="utf-8")
                log_fh.write(f"\n===== {step.name} · {datetime.now():%Y-%m-%d %H:%M:%S} · {' '.join(step.cmd)}\n")
            except OSError as exc:
                print(f"    ⚠ 日志写不了（{exc}），本步不落日志文件", flush=True)
        assert proc.stdout is not None
        for line in proc.stdout:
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
        step.exit_code = -1
        step.note = f"超时（>{int(timeout)}s）已强杀"


def _board_label(data_dir: Path, src: str, skipped: bool) -> str:
    n = _board_count(data_dir, src or "eltdx")
    if skipped:
        return "沿用库 · " + (f"{n} 个" if n else "板块数未知")
    return (f"THS · {n} 个" if n else "THS · 90（待落库确认）") if src == "ths" else (f"eltdx · {n} 个" if n else "eltdx · 128（待落库确认）")


def _panic_needs_backfill(panel_dir: Path) -> bool:
    p = panel_dir / "panic_breadth.json"
    try:
        return not p.is_file() or len(json.loads(p.read_text(encoding="utf-8")).get("series") or []) < 30
    except Exception:  # noqa: BLE001
        return True


def _resolve_ws_dir(data_dir: Path) -> Path:
    env_ws = os.environ.get("PANEL_V2_WS")
    return Path(env_ws).expanduser().resolve() if env_ws else data_dir.parent


def _cmd_for(step: str, py: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path,
             caliber_note: Optional[str], board_src: str = "eltdx",
             key_file: Optional[str] = None, with_daxiao_full: bool = False) -> List[str]:
    ws_dir = _resolve_ws_dir(data_dir)
    d_args = ["--data-dir", str(data_dir)]
    dp_args = d_args + ["--panel-dir", str(panel_dir)]
    common = dp_args + ["--pool-dir", str(pool_dir)]
    wdp = ["--ws", str(ws_dir), *dp_args]
    if step == "boards":
        if board_src == "ths":
            return [py, str(BOARDS_THS_PY), *d_args, *(["--key-file", str(Path(key_file).expanduser())] if key_file else [])]
        return [py, str(BOARDS_PY), *d_args, "--out-panel", str(panel_dir)]
    if step == "mainline":
        out_v3 = str(panel_dir / "amv_mainline_v3_latest.json")
        if MAINLINE_V3_PY.is_file() and _has_np_pd():
            return [py, str(MAINLINE_V3_PY), *d_args, "--out", out_v3, *(["--asof", date] if date else [])]
        return [py, str(MAINLINE_PY), *d_args, "--out", out_v3]
    if step == "score":
        out_sc = str(data_dir / "panel_v2" / "score")
        if SCORE_V6_PY.is_file() and _has_np_pd():
            return [py, str(SCORE_V6_PY), *dp_args, "--out", out_sc, *(["--asof", date] if date else [])]
        return [py, str(SCORE_PY), *d_args, "--out", out_sc]
    if step == "index880008":
        if THERMO_SNAP_PY.is_file():
            return [py, str(THERMO_SNAP_PY), *d_args]
        return [py, str(INDEX_880008_PY), *d_args, "--out", str(data_dir / "panel_v2" / "thermometer" / "index_880008_series.json")]
    table: dict[str, List[str]] = {
        "stock_names": [py, str(STOCK_NAMES_PY), *d_args],
        "sector": [py, str(SECTORS_PY), *dp_args],
        "kline": [py, str(KLINE_PY), *d_args],
        "amv": [py, str(AMV_PY), *dp_args, *(["--date", date] if date else [])],
        "sentiment": [py, str(SENTIMENT_PY), *(["--date", date] if date else []), *common],
        "panic": [py, str(PANIC_PY), *d_args, "--out", str(panel_dir / "panic_breadth.json"),
                  "--backfill" if _panic_needs_backfill(panel_dir) else "--append"],
        "hcl": [py, str(HCL_PY), *d_args, *(["--date", date] if date else [])],
        "daxiao": [py, str(DAXIAO_PY), *d_args, *([] if with_daxiao_full else ["--fast"])],
        "selection": [py, str(SELECTION_PY), *dp_args, *(["--date", date] if date else [])],
        "etf_snapshot": [py, str(ETF_SNAP_PY), *dp_args],
        "live": [py, str(LIVE_PY), *dp_args, "--once"],
        "valuation": [py, str(VALUATION_PY), "--ws", str(ws_dir), *d_args],
        "news": [py, str(NEWS_PY), *wdp, "--install-shim"],
        "starter_docs": [py, str(STARTER_DOCS_PY), *wdp],
        "ops_snap": [py, str(OPS_SNAP_PY), *wdp],
    }
    if step in table:
        return table[step]
    return [py, str(SIX_PY), *(["--date", date] if date else []), *common, "--allow-degraded",
            *(["--caliber-note", caliber_note] if caliber_note else [])]


def _products(step: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path) -> List[Path]:
    d8, ws_dir, thm = _date8(date) if date else "YYYYMMDD", _resolve_ws_dir(data_dir), data_dir / "panel_v2" / "thermometer"
    table: dict[str, List[Path]] = {
        "stock_names": [data_dir / "stock_names.json"],
        "boards": [data_dir / "ths_board.db", data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json"],
        "sector": [data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json"],
        "kline": [data_dir / "track_pool.db"],
        "amv": [data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json", panel_dir / "amv_regime_latest.json",
                panel_dir / "amv_breadth_latest.json", panel_dir / "position_cap_latest.json", panel_dir / "all_a_latest.json"],
        "sentiment": [pool_dir / f"hithink_{d8}_limitup.json", panel_dir / f"sector_ladder_{d8}.json",
                      data_dir / "track_pool.db", data_dir / "ths_index.db"],
        "panic": [panel_dir / "panic_breadth.json"],
        "hcl": [data_dir / "hcl_latest.json"],
        "index880008": [thm / "index_880008_series.json", thm / "margin_market_series.json", thm / "dragon_market_series.json"],
        "daxiao": [data_dir / "panel_v2" / "daxiao" / "daxiao_latest.json"],
        "mainline": [panel_dir / "amv_mainline_v3_latest.json"],
        "score": [data_dir / "panel_v2" / "score" / "latest.json",
                  *([data_dir / "panel_v2" / "perfect_chart" / "latest.json"] if PERFECT_CHART_PY.is_file() else [])],
        "selection": [panel_dir / "selection_latest.json"],
        "etf_snapshot": [panel_dir / "etf_snapshot_latest.json"],
        "live": [panel_dir / "amv_live.json", panel_dir / "intraday.json", panel_dir / "amv_live_sector_track.json"],
        "valuation": [ws_dir / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"],
        "news": [data_dir / "news" / "news.db"],
        "starter_docs": [ws_dir / "夏天-activity" / "概念追踪" / "概念与催化总表.md"],
        "ops_snap": [panel_dir / "ops_status.json"],
    }
    return table.get(step, [panel_dir / f"review_six_cells_{d8}.json", panel_dir / "review_six_cells_latest.json"])


def _six_hits(path: Path) -> str:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "六格产物读不出（命中数不可得）"
    cells = doc.get("cells") or []
    parts = [f"格{i}={c.get('n_matched') if c.get('n_matched') is not None else len(c.get('matched') or [])}"
             for i, c in enumerate(cells[:5], 1)]
    c6 = cells[5] if len(cells) > 5 else {}
    degraded = (doc.get("meta") or {}).get("degraded") or []
    return " ".join(parts) + f" · HHI={c6.get('hhi')}（涨停 {c6.get('total_limitup')} 家）" + (f" · 降级源 {len(degraded)} 项" if degraded else "")


def _parse_argv(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="daily_update.py", description="panel-v2 每日数据更新调度器")
    ap.add_argument("--date", default=None)
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    ap.add_argument("--panel-dir", default=None)
    ap.add_argument("--pool-dir", default=None)
    ap.add_argument("--skip", default="")
    ap.add_argument("--with-daxiao", action="store_true")
    ap.add_argument("--with-mainline", action="store_true")
    ap.add_argument("--board-source", choices=("auto", "ths", "eltdx"), default="auto")
    ap.add_argument("--ths-key-file", default=None)
    ap.add_argument("--caliber-note", default=None)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--timeout", type=float, default=1800.0)
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--log-dir", default=None)
    return ap.parse_args(list(argv) if argv is not None else None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_argv(argv)
    if not sys.stdout.isatty():
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    _Color.on = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    try:
        date_arg = _norm_date(args.date)
    except SystemExit as exc:
        print(exc)
        return 2

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else data_dir / "panel"
    pool_dir = (Path(args.pool_dir).expanduser().resolve() if args.pool_dir
                else (DEFAULT_POOL_DIR if data_dir == DEFAULT_DATA_DIR.resolve() else data_dir / "pool"))
    log_dir = Path(args.log_dir).expanduser().resolve() if args.log_dir else data_dir / "logs"

    skip: List[str] = []
    for raw in (x.strip().lower() for x in re.split(r"[,，\s]+", args.skip or "") if x.strip()):
        if raw not in SKIP_ALIAS:
            print(f"[daily_update] 不认识的 --skip 名：{raw!r}（可选 {', '.join(STEPS)}）")
            return 2
        if SKIP_ALIAS[raw] not in skip:
            skip.append(SKIP_ALIAS[raw])

    boards_db = data_dir / "amv_board.db"
    meta_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
    caliber_note = args.caliber_note
    date = date_arg or meta_latest
    if "boards" in skip and not boards_db.is_file():
        print(_Color.red(f"[daily_update] --skip boards 但 {boards_db} 不存在。"))
        return 1
    if "boards" in skip and not date and "sentiment" not in skip and "six" not in skip:
        print("[daily_update] 既跳过 boards 又没有可用日期：无法定位交易日。")
        return 1

    py = args.python
    if "boards" in skip:
        board_src, board_src_note, board_warn = "", "boards 已跳过（沿用现有板块库）", ""
    else:
        try:
            board_src, board_src_note, board_warn = _resolve_board_source(args.board_source, args.ths_key_file)
        except SystemExit as exc:
            print(_Color.red(str(exc)))
            return 2
    if board_warn:
        print(_Color.yellow(f"[板块源] ⚠ {board_warn}"))
    print(f"panel-v2 每日更新 · {datetime.now():%Y-%m-%d %H:%M:%S} | data={data_dir} | 板块源={board_src_note} | 日期={date or '待定'}\n")

    active_steps = list(STEPS)
    if args.with_daxiao and "daxiao" not in active_steps:
        active_steps.append("daxiao")

    if args.dry_run:
        for i, name in enumerate(active_steps, 1):
            print(f"[{i}/{len(active_steps)}] {name} · {STEP_TITLE[name]}")
            if name in skip or (name == "sector" and board_src == "eltdx" and "boards" not in skip):
                print("    · 跳过")
                continue
            cmd = _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note,
                           board_src=board_src, key_file=args.ths_key_file, with_daxiao_full=bool(args.with_daxiao))
            print("    cmd:", " ".join(f'"{c}"' if " " in c else c for c in cmd))
            for p in _products(name, date, data_dir, panel_dir, pool_dir):
                print(f"    out: {_rel(p)} ({'更新 ' + _mtime(p) if p.exists() else '新建'})")
        results = [Step(name, [], status=(SKIPPED if name in skip else DRY)) for name in active_steps]
        _print_summary(results, date, data_dir, panel_dir, pool_dir, dry_run=True, log_path=None,
                       board_label=_board_label(data_dir, board_src, skipped="boards" in skip))
        return 0

    run_start, log_path = time.time(), log_dir / f"daily_update_{datetime.now():%Y%m%d_%H%M%S}.log"
    results: List[Step] = []
    blocked = ""
    try:
        for i, name in enumerate(active_steps, 1):
            print(f"[{i}/{len(active_steps)}] {name} · {STEP_TITLE[name]}")
            if name in skip:
                results.append(Step(name, [], status=SKIPPED, note="--skip"))
                continue
            if name == "sector" and board_src == "eltdx" and "boards" not in skip:
                results.append(Step(name, [], status=SKIPPED, note="eltdx 源已由 boards 写入份额"))
                continue
            if blocked:
                results.append(Step(name, [], status=SKIPPED, note=f"前置失败：{blocked}"))
                continue
            if name == "six" and not date:
                results.append(Step(name, [], status=FAILED, note="没有目标交易日"))
                blocked = "six"
                continue
            cmd = _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note,
                           board_src=board_src, key_file=args.ths_key_file, with_daxiao_full=bool(args.with_daxiao))
            step = Step(name, cmd)
            step_start = time.time()
            _run_step(step, log_path, args.timeout, args.quiet)
            step.products = _products(name, date, data_dir, panel_dir, pool_dir)

            if name in ("boards", "sector"):
                if step.exit_code != 0:
                    step.status, step.note, blocked = FAILED, step.note or f"退出码 {step.exit_code}", name
                else:
                    step.status = OK
                    new_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
                    if not date_arg and new_latest:
                        date = new_latest
                    elif name == "boards" and date_arg and new_latest and new_latest != date_arg:
                        step.note = f"落库最新 {new_latest} ≠ 目标 {date_arg}"
                    if not caliber_note:
                        caliber_note = _store_meta(boards_db, "caliber") or None
                    ok, why = (_board_series_ok(data_dir, panel_dir, date or new_latest, board_src, since=step_start)
                               if name == "boards" else _sector_ok(data_dir, panel_dir, date))
                    if not ok:
                        step.status, step.note, blocked = FAILED, why, name
            elif name == "amv":
                used_ths_fb = False
                if step.exit_code != 0 and board_src == "ths" and (data_dir / "ths_board.db").is_file():
                    if not _ro_query(boards_db, "select count(*) from sector_daily where level='L2'") and SECTORS_PY.is_file():
                        fb = Step("sector", [py, str(SECTORS_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)])
                        _run_step(fb, log_path, args.timeout, args.quiet)
                        step.elapsed += fb.elapsed
                        used_ths_fb = (fb.exit_code == 0)
                if not _ro_query(boards_db, "select count(*) from sector_daily where level='L2'"):
                    step.status, blocked = FAILED, "amv"
                    step.note = (step.note or f"退出码 {step.exit_code}") + " · 核心库 amv_board.db 未生成"
                else:
                    new_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
                    if not date_arg and new_latest:
                        date = new_latest
                    if not args.caliber_note and (amv_cal := _store_meta(boards_db, "caliber")):
                        caliber_note = amv_cal
                    if step.exit_code == 0:
                        step.status = OK
                    else:
                        step.status = DEGRADED
                        step.note = (step.note or f"退出码 {step.exit_code}") + (" · 已由 THS 成分份额兜底合成" if used_ths_fb else " · 沿用已有份额口径继续")
            elif name == "six":
                if step.exit_code == 0:
                    step.status, step.note = OK, _six_hits(panel_dir / f"review_six_cells_{_date8(date)}.json")
                else:
                    step.status, step.note = FAILED, step.note or f"退出码 {step.exit_code}"
            else:
                step.status = OK if step.exit_code == 0 else DEGRADED
                if step.exit_code != 0:
                    step.note = (step.note or f"退出码 {step.exit_code}") + " · 可选步降级，主链继续"
                if name == "score" and PERFECT_CHART_PY.is_file() and _has_np_pd():
                    pc = Step("perfect_chart", [py, str(PERFECT_CHART_PY), "--data-dir", str(data_dir),
                                                "--out-dir", str(data_dir / "panel_v2" / "perfect_chart"), *(["--date", date] if date else [])])
                    _run_step(pc, log_path, args.timeout, args.quiet)
                    step.elapsed += pc.elapsed
                    if pc.exit_code != 0:
                        step.note = (step.note + "；" if step.note else "") + f"完美图子步降级({pc.note or f'退出码 {pc.exit_code}'})"
            print(f"    → {step.status}  {_fmt_secs(step.elapsed)}  {step.note}\n", flush=True)
            results.append(step)
    except KeyboardInterrupt:
        print("\n[daily_update] 收到中断，已停止。")
        return 130

    board_lbl = _board_label(data_dir, board_src, skipped="boards" in skip)
    if any(r.name == "boards" and r.status == FAILED for r in results):
        board_lbl = f"{board_src or 'eltdx'} · 未落库"
    _print_summary(results, date, data_dir, panel_dir, pool_dir, dry_run=False, log_path=log_path,
                   board_label=board_lbl, run_start=run_start)
    failed_req = [r for r in results if r.status == FAILED and (REQUIRED[r.name] or r.name == "amv")]
    if failed_req:
        print(_Color.red(f"退出码 1：必需步失败（{', '.join(r.name for r in failed_req)}）"))
        return 1
    degraded = [r for r in results if r.status == DEGRADED]
    print(_Color.yellow(f"退出码 0（含降级：{', '.join(r.name for r in degraded)}）") if degraded else "退出码 0：完成")
    return 0


def _print_summary(results: Sequence[Step], date: str, data_dir: Path, panel_dir: Path, pool_dir: Path,
                   dry_run: bool, log_path: Optional[Path], board_label: str = "—", run_start: float = 0.0) -> None:
    head = ("步骤", "状态", "耗时", "板块源", "产物路径", "备注")
    rows: List[Tuple[str, str, str, str, str, str]] = []
    for r in results:
        if r.status == SKIPPED:
            prod = "—"
        elif dry_run:
            prod = _rel(_products(r.name, date, data_dir, panel_dir, pool_dir)[0])
        else:
            prods = [p for p in r.products if p.exists()]
            prod = "（无产物）" if not prods else _rel(prods[0]) + (f" 等 {len(prods)} 个" if len(prods) > 1 else "")
        rows.append((r.name, r.status, _fmt_secs(r.elapsed) if not dry_run else "—",
                     board_label if r.name == "boards" else "—", prod, r.note))
    widths = [max(_w(head[i]), max((_w(row[i]) for row in rows), default=0)) for i in range(6)]
    print("== 汇总 ==")
    print("  ".join(_pad(head[i], widths[i]) for i in range(6)).rstrip())
    print("  ".join("-" * widths[i] for i in range(6)))
    for row in rows:
        cells = [_pad(row[i], widths[i]) for i in range(6)]
        if row[1] == DEGRADED:
            cells[1] = _Color.yellow(_pad("[降级]", widths[1]))
        elif row[1] == FAILED:
            cells[1] = _Color.red(_pad(row[1], widths[1]))
        print(("  ".join(cells)).rstrip())
    ok_n = sum(1 for r in results if r.status == OK)
    print(f"\n总耗时 {_fmt_secs(sum(r.elapsed for r in results))} · 步骤 {ok_n}/{len(results)} 成功 · 板块源 {board_label}")
    if log_path is not None:
        print(f"运行日志：{log_path}")
    if date:
        print(f"目标交易日：{date}")


if __name__ == "__main__":
    sys.exit(main())
