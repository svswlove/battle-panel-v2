# -*- coding: utf-8 -*-
"""panel-v2 每日数据更新 · 一条命令跑完整链（调度层，不含任何算法）。

三个既有脚本都是独立可跑的，这里只做**串行编排 + 计时 + 汇总**，不改它们的行为：

| 顺序 | 脚本 | 主要产物 |
|---|---|---|
| 1 boards    | `tools/data_sources/build_boards_ths.py`（同花顺，90 个板块）**或** `tools/data_sources/build_boards.py`（eltdx，128 个板块） | `{data}/ths_board.db`、`{data}/amv_board.db`、`{panel}/sector_temp_latest.json` |
| 2 sentiment | `tools/data_sources/build_sentiment.py` | `{pool}/hithink_{YYYYMMDD}_limitup.json`、`{panel}/sector_ladder_{YYYYMMDD}.json`、`{data}/track_pool.db::sentiment`、`{data}/ths_index.db::index_daily` |
| 3 six       | `tools/review_six_build.py` | `{panel}/review_six_cells_{YYYYMMDD}.json` + `_latest.json` |

## boards 的板块源怎么选（不写死）

`--board-source auto|ths|eltdx`，缺省 `auto`：

| 情况 | auto 的处置 |
|---|---|
| `build_boards_ths.py` 不存在 | 走 eltdx，汇总里注明「同花顺脚本尚未就位」 |
| 脚本在 + 有凭据（环境变量 `HITHINK_KEY`，或 `--ths-key-file` 指向的文件存在且非空） | 走 THS |
| 脚本在 + 没凭据 | 走 eltdx，打一行醒目提示（128 ≠ 90，口径不同不混用） |

`--board-source ths` 是**硬要求**：没凭据或缺脚本时直接报错并说明缺什么，不静默降级。
凭据只判「环境变量非空 / 文件存在且非空」，**不认识也不打印 key 内容**。
两条路都不可用才算 boards 这一步失败。

> **THS 路目前的边界（实测 2026-11-20）**：`build_boards_ths.py` 只写 `ths_board.db` 的清单/成分，
> `amv_board.db::sector_daily` 与 `sector_temp_latest.json` 仍只有 `build_boards.py` 在写。
> 所以选了 THS 也**不会**自动混着跑 eltdx（口径不同不混），boards 这一步会在「份额序列没到位」处硬失败并点名，
> 不会带着半个源往下走。等 THS 那边补上份额序列，本脚本一行不用改。

## 阻断规则（前一步失败，后面怎么走）

| 失败步 | 处置 | 理由 |
|---|---|---|
| boards | **后续全部跳过**，直接收尾，退出码 1 | 没有板块清单/份额序列，六格的格1–格5 一个都算不出来，硬跑只会拿旧库冒充今天 |
| sentiment | **六格照跑，但整趟标「降级」**（汇总里标黄），退出码仍 0 | 涨停池/情绪是格2/3/4/6 的输入；`review_six_build.py --allow-degraded` 允许缺 O 档，若连 ladder/池都缺它会自己报缺源失败——那就按「六格失败」处理，退出码 1 |
| six | 退出码 1 | 六格是交付物本身 |

退出码：**全成功 0；只有降级 0（汇总标黄）；任一必需步（boards / six）失败 1**。
参数/环境错（未知 `--skip` 名、目录不可用、缺 eltdx 之类）也返回 1，且不启动任何子进程。

## 写盘边界

只往 `--data-dir` / `--panel-dir` / `--pool-dir` 里写（外加 `--data-dir/logs/` 下的运行日志）。
**默认目录取的是三个脚本自己的缺省值**（工作区根 `data/`、`夏天-activity/工具/xiaoshi_cache`），
所以裸跑 `python tools/daily_update.py` 与手动依次跑三个脚本等价。
`--data-dir` 被显式指到别处而 `--pool-dir` 未给时，池子目录回落到 `<data-dir>/pool`——防止「想跑沙盒却把文件写进生产池子」。

## 用法

```powershell
python tools\\daily_update.py                       # 最新交易日，默认目录，真跑
python tools\\daily_update.py --dry-run             # 只打印每一步将执行的命令，不执行不落盘
python tools\\daily_update.py --skip boards         # 只更新情绪+六格（板块库已有）
python tools\\daily_update.py --date 2026-11-20 --data-dir D:\\d --panel-dir D:\\d\\panel --pool-dir D:\\d\\pool
```

耗时参考（2026-11-20 实测）：boards ~190s + sentiment ~126s + six ~3s ≈ 5.5 分钟。
"""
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

ROOT = Path(__file__).resolve().parents[1]              # panel-v2
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DEFAULT_DATA_DIR = WS / "data"
DEFAULT_POOL_DIR = WS / "夏天-activity" / "工具" / "xiaoshi_cache"

STOCK_NAMES_PY = ROOT / "tools" / "common" / "build_stock_names.py"
BOARDS_PY = ROOT / "tools" / "data_sources" / "build_boards.py"
# 2026-11-20（同花顺源补丁）：THS 路只建清单/成分，份额要单独合成；eltdx 路的 build_boards 已自带。
SECTORS_PY = ROOT / "tools" / "data_sources" / "build_sector_daily.py"
BOARDS_THS_PY = ROOT / "tools" / "data_sources" / "build_boards_ths.py"
KLINE_PY = ROOT / "tools" / "data_sources" / "build_kline.py"
AMV_PY = ROOT / "tools" / "amv_engine.py"
SENTIMENT_PY = ROOT / "tools" / "data_sources" / "build_sentiment.py"
PANIC_PY = ROOT / "tools" / "data_sources" / "build_panic_breadth.py"
HCL_PY = ROOT / "tools" / "data_sources" / "build_hcl.py"
INDEX_880008_PY = ROOT / "tools" / "market_temp" / "index_880008_daily.py"
THERMO_SNAP_PY = ROOT / "tools" / "market_temp" / "refresh_thermometer_snapshots.py"
SIX_PY = ROOT / "tools" / "review" / "review_six_build.py"
DAXIAO_PY = ROOT / "tools" / "daxiao" / "jzz_build.py"
MAINLINE_PY = ROOT / "tools" / "mainline_engine.py"
MAINLINE_V3_PY = ROOT / "tools" / "mainline_v3.py"
SCORE_PY = ROOT / "tools" / "score_engine.py"
SCORE_V6_PY = ROOT / "tools" / "stock_score_engine.py"
PERFECT_CHART_PY = ROOT / "tools" / "perfect_chart_engine.py"
SELECTION_PY = ROOT / "tools" / "selection_engine.py"
ETF_SNAP_PY = ROOT / "tools" / "data_sources" / "build_etf_snapshot.py"
LIVE_PY = ROOT / "tools" / "live_collector.py"
VALUATION_PY = ROOT / "tools" / "build_valuation_peg.py"
NEWS_PY = ROOT / "tools" / "data_sources" / "build_news.py"
STARTER_DOCS_PY = ROOT / "tools" / "seed_starter_docs.py"
OPS_SNAP_PY = ROOT / "tools" / "build_ops_snapshot.py"

STEPS: Tuple[str, ...] = (
    "stock_names", "boards", "kline", "amv", "mainline", "sentiment", "panic",
    "hcl", "index880008", "score", "selection", "etf_snapshot", "six",
    "live", "valuation", "daxiao", "news", "starter_docs", "ops_snap",
)
OPTIONAL_STEPS: Tuple[str, ...] = ()
STEP_TITLE = {
    "stock_names": "全 A 个股与 ETF 中文名称表（stock_names.json）",
    "boards": "板块骨架（清单 / 成分 / 初始份额）",
    "sector": "板块份额合成（THS 源专用；eltdx 源已在 boards 里写）",
    "kline": "全 A 不复权日线 + 流通股本（track_pool.db）",
    "amv": "AMV v9 活跃市值引擎 + 三件套（amv_board.db / regime / breadth / cap / all_a）",
    "mainline": "0AMV 主线雷达 v3（优先完整版 mainline_v3.py，缺 numpy/pandas 回退降级版）",
    "sentiment": "涨停池 + 情绪 + 两市成交额",
    "panic": "恐慌广度（panic_breadth.json）",
    "hcl": "HCL 高切低行业离散度（hcl_latest.json）",
    "index880008": "温度计轻快照（880008 日线 + 全市场两融 + 龙虎榜序列）",
    "score": "个股 v6 六维正交实战打分 + DNA R3 + 纯量价完美图初筛（公开版，缺 numpy/pandas 回退轻量版）",
    "selection": "盘后选股快照（公用版经典规则选股引擎 selection_engine.py）",
    "etf_snapshot": "ETF 日度快照（etf_snapshot_latest.json）",
    "six": "六格生成器",
    "live": "盘中指数/广度/板块轨迹快照（live_collector.py --once）",
    "valuation": "PEG 与核心标的估值雷达（peg_dashboard.html）",
    "daxiao": "大霄观测指数与宏观快照（默认快速模式，--with-daxiao 全量）",
    "news": "快讯事件库采集与便携垫片（news.db）",
    "starter_docs": "概念追踪与每日复盘首跑引导种子（不覆盖已有文件）",
    "ops_snap": "后台状态监控快照与轻量底座（ops_status.json）",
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

# 状态
OK, DEGRADED, SKIPPED, FAILED, DRY = "OK", "降级", "跳过", "失败", "DRY"
REQUIRED = {
    "stock_names": False,
    "boards": True,
    "sector": True,
    "kline": False,
    "amv": False,
    "mainline": False,
    "sentiment": False,
    "panic": False,
    "hcl": False,
    "index880008": False,
    "score": False,
    "selection": False,
    "etf_snapshot": False,
    "six": True,
    "live": False,
    "valuation": False,
    "daxiao": False,
    "news": False,
    "starter_docs": False,
    "ops_snap": False,
}


def _has_np_pd() -> bool:
    return bool(importlib.util.find_spec("numpy") and importlib.util.find_spec("pandas"))


# ---------------------------------------------------------------- 小工具
class _Color:
    """终端有 TTY 且没设 NO_COLOR 才上色；重定向到文件/管道时保持纯文本。"""

    on = False

    @classmethod
    def yellow(cls, s: str) -> str:
        return f"\033[33m{s}\033[0m" if cls.on else s

    @classmethod
    def red(cls, s: str) -> str:
        return f"\033[31m{s}\033[0m" if cls.on else s

    @classmethod
    def dim(cls, s: str) -> str:
        return f"\033[2m{s}\033[0m" if cls.on else s


def _w(s: str) -> int:
    """显示宽度：东亚宽字符算 2 列，用来对齐中文表格。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in str(s))


def _pad(s: str, width: int) -> str:
    s = str(s)
    return s + " " * max(0, width - _w(s))


def _norm_date(raw: Optional[str]) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        raise SystemExit(f"[daily_update] 日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _safe_norm_date(raw: Optional[str]) -> str:
    """将 store_meta.latest_date（支持 YYYYMMDD / YYYY-MM-DD）安全归一为 YYYY-MM-DD，异常返回空串。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        return ""
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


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
    """表格里先试仓库/工作区相对路径，短一点；不在树下就用绝对路径。"""
    for base in (ROOT, WS):
        try:
            return path.resolve().relative_to(base.resolve()).as_posix()
        except (ValueError, OSError):
            continue
    return path.as_posix()


def _ro_query(db: Path, sql: str, params: Sequence[Any] = ()) -> Optional[Any]:
    """只读打开（mode=ro）：绝不因为「看一眼」就建出 -wal 或空库。"""
    if not db.is_file():
        return None
    uri = f"{db.resolve().as_uri()}?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            row = con.execute(sql, params).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def _store_meta(db: Path, key: str) -> Optional[str]:
    val = _ro_query(db, "select value from store_meta where key=?", (key,))
    return None if val is None else str(val)


# ---------------------------------------------------------------- 板块源选择
def _key_probe(key_file: Optional[str]) -> Tuple[bool, str]:
    """只判凭据「在不在」，绝不开文件读内容、绝不打印 key。"""
    env_val = os.environ.get("HITHINK_KEY") or ""
    if env_val.strip():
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
    """从库/元数据里读板块数：不用写死的 90 / 128 充数。"""
    if src == "ths":
        n = _ro_query(data_dir / "ths_board.db", "select count(*) from board where sw_level=2")
        return int(n) if n else None
    meta = _store_meta(data_dir / "amv_board.db", "l2_boards")
    if meta:
        try:
            return int(float(meta))
        except ValueError:
            pass
    n = _ro_query(data_dir / "ths_board.db", "select count(*) from board where sw_level=2")
    return int(n) if n is not None else None


def _board_series_ok(data_dir: Path, panel_dir: Path, date: str, src: str,
                     since: float = 0.0) -> Tuple[bool, str]:
    """boards 步的收口检查。

    2026-11-20 拆分：THS 源把「清单」与「份额」拆成两步（boards 建清单、sector 合成份额），
    所以 THS 在这里**只验清单**；份额与 sector_temp 由 `_sector_ok` 在 sector 步后验。
    eltdx 源仍是一步到位（build_boards.py 自己写份额），保持原来的全量检查。
    """
    if src == "ths":
        n = _ro_query(data_dir / "ths_board.db", "select count(*) from board where sw_level=2")
        if not n:
            return False, "THS 清单没落库（ths_board.db 里没有 sw_level=2 的行）"
        return True, ""
    if not date:
        return False, "板块库没给出最新交易日（store_meta.latest_date 为空）"
    return _sector_ok(data_dir, panel_dir, date)


def _sector_ok(data_dir: Path, panel_dir: Path, date: str) -> Tuple[bool, str]:
    """份额序列 + sector_temp 是否到位（eltdx 在 boards 后验，THS 在 sector 后验）。"""
    if not date:
        return False, "份额步没能确定目标交易日（store_meta.latest_date 为空）"
    n = _ro_query(data_dir / "amv_board.db",
                  "select count(*) from sector_daily where date=? and level='L2'", (date,))
    if not n:
        return False, f"缺份额序列：amv_board.db::sector_daily 没有 {date} 的 L2 行"
    temp = panel_dir / "sector_temp_latest.json"
    if not temp.is_file():
        return False, f"缺 {temp}"
    try:
        d = json.loads(temp.read_text(encoding="utf-8")).get("date")
    except (OSError, ValueError):
        return False, f"{temp} 读不出或不是 JSON"
    if str(d) != date:
        return False, f"sector_temp_latest.json 日期={d} ≠ 目标日 {date}"
    return True, ""


def _resolve_board_source(pref: str, key_file: Optional[str]) -> Tuple[str, str, str]:
    """返回 (src, 给表头/汇总用的说明, 警告提示)。src 为 'ths' / 'eltdx'，做不到时抛 SystemExit。"""
    has_key, key_why = _key_probe(key_file)
    script_ok = BOARDS_THS_PY.is_file()

    if pref == "eltdx":
        return "eltdx", "按 --board-source eltdx 指定（不查同花顺）", ""

    if pref == "ths":
        if not script_ok:
            raise SystemExit(f"[daily_update] --board-source ths 做不到：{BOARDS_THS_PY} 不存在（同花顺取数脚本尚未就位）。")
        if not has_key:
            raise SystemExit(
                f"[daily_update] --board-source ths 做不到：{key_why}。"
                "要么设环境变量 HITHINK_KEY，要么 --ths-key-file <文件>；"
                "不想用同花顺就去掉这个参数走 auto/eltdx。")
        return "ths", f"THS（同花顺，90 个板块口径）· {key_why}", ""

    # auto
    if not script_ok:
        return ("eltdx",
                "eltdx（同花顺脚本尚未就位，自动回落）",
                f"同花顺取数脚本尚未就位（{BOARDS_THS_PY.name} 不存在）→ 本次用 eltdx 板块（128 个）")
    if not has_key:
        return ("eltdx",
                "eltdx（无同花顺凭据，自动回落）",
                "本次用的是 eltdx 板块（128 个），与同花顺口径（90 个）不同，历史数据不要混用")
    return "ths", f"THS（同花顺，90 个板块口径）· {key_why}", ""


# ---------------------------------------------------------------- 步骤执行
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
    """跑一个子进程：实时回显 + 落日志 + 计时 + 退出码。超时则杀掉按失败处理。"""
    t0 = time.perf_counter()
    env = os.environ.copy()
    # 子进程 stdout 是管道：统一 UTF-8，父进程按 UTF-8 读，避免 cp936 半路炸
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    killed = threading.Event()

    def _kill() -> None:
        killed.set()
        try:
            proc.kill()
        except Exception:                                   # noqa: BLE001
            pass

    timer = threading.Timer(timeout, _kill) if timeout > 0 else None
    if timer:
        timer.daemon = True
        timer.start()
    log_fh = None
    try:
        proc = subprocess.Popen(
            step.cmd, cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_fh = log_path.open("a", encoding="utf-8")
                log_fh.write(f"\n===== {step.name} · {datetime.now():%Y-%m-%d %H:%M:%S} · "
                             f"{' '.join(step.cmd)}\n")
            except OSError as exc:
                # 日志写不了不能拖死整条链：告警后裸跑（屏幕照样有输出）
                print(f"    ⚠ 日志写不了（{exc}），本步不落日志文件", flush=True)
                log_fh = None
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
    """汇总表「板块源」列：写清 THS / eltdx + 板块数，不只写“成功”。"""
    if skipped:
        n = _board_count(data_dir, src or "eltdx")
        return "沿用库 · " + (f"{n} 个" if n else "板块数未知")
    if src == "ths":
        n = _board_count(data_dir, "ths")
        return f"THS · {n} 个" if n else "THS · 90（待落库确认）"
    n = _board_count(data_dir, "eltdx")
    return f"eltdx · {n} 个" if n else "eltdx · 128（待落库确认）"


def _panic_needs_backfill(panel_dir: Path) -> bool:
    p = panel_dir / "panic_breadth.json"
    if not p.is_file():
        return True
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return len(doc.get("series") or []) < 30
    except Exception:  # noqa: BLE001
        return True


def _resolve_ws_dir(data_dir: Path) -> Path:
    env_ws = os.environ.get("PANEL_V2_WS")
    return Path(env_ws).expanduser().resolve() if env_ws else data_dir.parent


def _cmd_for(step: str, py: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path,
             caliber_note: Optional[str], board_src: str = "eltdx",
             key_file: Optional[str] = None, with_daxiao_full: bool = False) -> List[str]:
    ws_dir = _resolve_ws_dir(data_dir)
    if step == "stock_names":
        return [py, str(STOCK_NAMES_PY), "--data-dir", str(data_dir)]
    if step == "boards":
        if board_src == "ths":
            cmd = [py, str(BOARDS_THS_PY), "--data-dir", str(data_dir)]
            if key_file:
                cmd += ["--key-file", str(Path(key_file).expanduser())]
            return cmd
        return [py, str(BOARDS_PY), "--data-dir", str(data_dir), "--out-panel", str(panel_dir)]
    common = ["--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--pool-dir", str(pool_dir)]
    if step == "sector":
        return [py, str(SECTORS_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
    if step == "kline":
        return [py, str(KLINE_PY), "--data-dir", str(data_dir)]
    if step == "amv":
        return [py, str(AMV_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)] + (
            ["--date", date] if date else []
        )
    if step == "sentiment":
        return [py, str(SENTIMENT_PY)] + (["--date", date] if date else []) + common
    if step == "panic":
        mode_flag = "--backfill" if _panic_needs_backfill(panel_dir) else "--append"
        return [py, str(PANIC_PY), "--data-dir", str(data_dir), "--out", str(panel_dir / "panic_breadth.json"), mode_flag]
    if step == "hcl":
        return [py, str(HCL_PY), "--data-dir", str(data_dir)] + (["--date", date] if date else [])
    if step == "index880008":
        if THERMO_SNAP_PY.is_file():
            return [py, str(THERMO_SNAP_PY), "--data-dir", str(data_dir)]
        return [
            py, str(INDEX_880008_PY),
            "--data-dir", str(data_dir),
            "--out", str(data_dir / "panel_v2" / "thermometer" / "index_880008_series.json"),
        ]
    if step == "daxiao":
        cmd = [py, str(DAXIAO_PY), "--data-dir", str(data_dir)]
        if not with_daxiao_full:
            cmd.append("--fast")
        return cmd
    if step == "mainline":
        out_v3 = str(panel_dir / "amv_mainline_v3_latest.json")
        if MAINLINE_V3_PY.is_file() and _has_np_pd():
            return [py, str(MAINLINE_V3_PY), "--data-dir", str(data_dir), "--out", out_v3] + (
                ["--asof", date] if date else []
            )
        return [py, str(MAINLINE_PY), "--data-dir", str(data_dir), "--out", out_v3]
    if step == "score":
        out_sc = str(data_dir / "panel_v2" / "score")
        if SCORE_V6_PY.is_file() and _has_np_pd():
            return [py, str(SCORE_V6_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--out", out_sc] + (
                ["--asof", date] if date else []
            )
        return [py, str(SCORE_PY), "--data-dir", str(data_dir), "--out", out_sc]
    if step == "selection":
        return [py, str(SELECTION_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)] + (
            ["--date", date] if date else []
        )
    if step == "etf_snapshot":
        return [py, str(ETF_SNAP_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
    if step == "live":
        return [py, str(LIVE_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--once"]
    if step == "valuation":
        return [py, str(VALUATION_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir)]
    if step == "news":
        return [py, str(NEWS_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir), "--install-shim"]
    if step == "starter_docs":
        return [py, str(STARTER_DOCS_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
    if step == "ops_snap":
        return [py, str(OPS_SNAP_PY), "--ws", str(ws_dir), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
    cmd = [py, str(SIX_PY)] + (["--date", date] if date else []) + common + ["--allow-degraded"]
    if caliber_note:
        cmd += ["--caliber-note", caliber_note]
    return cmd


def _products(step: str, date: str, data_dir: Path, panel_dir: Path, pool_dir: Path) -> List[Path]:
    d8 = _date8(date) if date else "YYYYMMDD"
    ws_dir = _resolve_ws_dir(data_dir)
    if step == "stock_names":
        return [data_dir / "stock_names.json"]
    if step == "boards":
        return [data_dir / "ths_board.db", data_dir / "amv_board.db",
                panel_dir / "sector_temp_latest.json"]
    if step == "sector":
        return [data_dir / "amv_board.db", panel_dir / "sector_temp_latest.json"]
    if step == "kline":
        return [data_dir / "track_pool.db"]
    if step == "amv":
        return [
            data_dir / "amv_board.db",
            panel_dir / "sector_temp_latest.json",
            panel_dir / "amv_regime_latest.json",
            panel_dir / "amv_breadth_latest.json",
            panel_dir / "position_cap_latest.json",
            panel_dir / "all_a_latest.json",
        ]
    if step == "sentiment":
        return [pool_dir / f"hithink_{d8}_limitup.json",
                panel_dir / f"sector_ladder_{d8}.json",
                data_dir / "track_pool.db", data_dir / "ths_index.db"]
    if step == "panic":
        return [panel_dir / "panic_breadth.json"]
    if step == "hcl":
        return [data_dir / "hcl_latest.json"]
    if step == "index880008":
        thm_dir = data_dir / "panel_v2" / "thermometer"
        return [
            thm_dir / "index_880008_series.json",
            thm_dir / "margin_market_series.json",
            thm_dir / "dragon_market_series.json",
        ]
    if step == "daxiao":
        return [data_dir / "panel_v2" / "daxiao" / "daxiao_latest.json"]
    if step == "mainline":
        return [panel_dir / "amv_mainline_v3_latest.json"]
    if step == "score":
        prods = [data_dir / "panel_v2" / "score" / "latest.json"]
        if PERFECT_CHART_PY.is_file():
            prods.append(data_dir / "panel_v2" / "perfect_chart" / "latest.json")
        return prods
    if step == "selection":
        return [panel_dir / "selection_latest.json"]
    if step == "etf_snapshot":
        return [panel_dir / "etf_snapshot_latest.json"]
    if step == "live":
        return [panel_dir / "amv_live.json", panel_dir / "intraday.json", panel_dir / "amv_live_sector_track.json"]
    if step == "valuation":
        return [ws_dir / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"]
    if step == "news":
        return [data_dir / "news" / "news.db"]
    if step == "starter_docs":
        return [ws_dir / "夏天-activity" / "概念追踪" / "概念与催化总表.md"]
    if step == "ops_snap":
        return [panel_dir / "ops_status.json"]
    return [panel_dir / f"review_six_cells_{d8}.json", panel_dir / "review_six_cells_latest.json"]


# ---------------------------------------------------------------- 六格命中
def _six_hits(path: Path) -> str:
    """从落盘产物里读命中数：格1–格5 的 n_matched + 格6 的 HHI。不靠解析 stdout。"""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "六格产物读不出（命中数不可得）"
    cells = doc.get("cells") or []
    parts: List[str] = []
    for i, c in enumerate(cells[:5], 1):
        n = c.get("n_matched")
        if n is None:
            n = len(c.get("matched") or [])
        parts.append(f"格{i}={n}")
    c6 = cells[5] if len(cells) > 5 else {}
    tail = f"HHI={c6.get('hhi')}（涨停 {c6.get('total_limitup')} 家）"
    degraded = (doc.get("meta") or {}).get("degraded") or []
    note = f" · 降级源 {len(degraded)} 项" if degraded else ""
    return " ".join(parts) + " · " + tail + note


# ---------------------------------------------------------------- 主流程
def _parse_argv(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="daily_update.py",
        description="panel-v2 每日数据更新：boards → sentiment → six 串行一条命令跑完（只编排，不改三个脚本）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("阻断规则：boards 失败 → 后续全跳过（退出码 1）；sentiment 失败 → 六格照跑并标降级"
                "（退出码 0，汇总标黄）；six 失败 → 退出码 1。\n"
                "示例：\n"
                "  python tools/daily_update.py --dry-run\n"
                "  python tools/daily_update.py --data-dir D:\\d --panel-dir D:\\d\\panel --pool-dir D:\\d\\pool\n"
                "  python tools/daily_update.py --skip boards,sentiment   # 只重跑六格\n"),
    )
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD / YYYYMMDD，默认取最新交易日（boards 跑完后的 store_meta.latest_date）")
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help=f"库目录，默认 {DEFAULT_DATA_DIR}")
    ap.add_argument("--panel-dir", default=None, help="面板产物目录，默认 <data-dir>/panel")
    ap.add_argument("--pool-dir", default=None,
                    help=f"涨停池目录，默认 {DEFAULT_POOL_DIR}（若 --data-dir 被改到别处则回落 <data-dir>/pool）")
    ap.add_argument("--skip", default="", help="跳步：boards,kline,amv,sentiment,panic,index880008,six 的逗号分隔子集")
    ap.add_argument("--with-daxiao", action="store_true", help="追加运行大小盘剪刀差（tools/daxiao/jzz_build.py）")
    ap.add_argument("--with-mainline", action="store_true", help="追加运行主线降级引擎（tools/mainline_engine.py）")
    ap.add_argument("--board-source", choices=("auto", "ths", "eltdx"), default="auto",
                    help="板块源：auto（缺省，有凭据且脚本在就走 THS）/ ths（没凭据即报错）/ eltdx")
    ap.add_argument("--ths-key-file", default=None,
                    help="同花顺凭据文件；也可用环境变量 HITHINK_KEY。只判存在性，不读内容、不打印")
    ap.add_argument("--caliber-note", default=None,
                    help="份额口径说明，默认读 <data-dir>/amv_board.db::store_meta.caliber")
    ap.add_argument("--dry-run", action="store_true", help="只打印每一步将执行的命令，不执行、不落盘")
    ap.add_argument("--python", default=sys.executable, help="子进程用的解释器，默认当前解释器")
    ap.add_argument("--timeout", type=float, default=1800.0, help="单步超时秒数，默认 1800（超时按失败处理）")
    ap.add_argument("--quiet", action="store_true", help="不实时回显子进程输出（日志照样写）")
    ap.add_argument("--log-dir", default=None, help="日志目录，默认 <data-dir>/logs")
    return ap.parse_args(list(argv) if argv is not None else None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_argv(argv)
    if not sys.stdout.isatty():
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:                                   # noqa: BLE001
            pass
    _Color.on = sys.stdout.isatty() and not os.environ.get("NO_COLOR")

    try:
        date_arg = _norm_date(args.date)
    except SystemExit as exc:
        print(exc)
        return 2

    # ---- 目录解析
    data_dir = Path(args.data_dir).expanduser().resolve()
    if args.panel_dir:
        panel_dir = Path(args.panel_dir).expanduser().resolve()
    else:
        panel_dir = data_dir / "panel"
    if args.pool_dir:
        pool_dir = Path(args.pool_dir).expanduser().resolve()
    elif data_dir == DEFAULT_DATA_DIR.resolve():
        pool_dir = DEFAULT_POOL_DIR
    else:
        pool_dir = data_dir / "pool"
    log_dir = Path(args.log_dir).expanduser().resolve() if args.log_dir else data_dir / "logs"

    # ---- 跳步解析
    skip: List[str] = []
    for raw in re.split(r"[,，\s]+", args.skip or ""):
        raw = raw.strip().lower()
        if not raw:
            continue
        if raw not in SKIP_ALIAS:
            print(f"[daily_update] 不认识的 --skip 名：{raw!r}（可选 {', '.join(STEPS)}）")
            return 2
        name = SKIP_ALIAS[raw]
        if name not in skip:
            skip.append(name)

    boards_db = data_dir / "amv_board.db"
    meta_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
    caliber_meta = _store_meta(boards_db, "caliber") or ""
    caliber_note = args.caliber_note

    # ---- 目标日：给了就用；没给就先看现成库，boards 跑完再定一次
    if date_arg:
        date, date_src = date_arg, "来自 --date"
        if meta_latest and date_arg < meta_latest:
            print(f"[daily_update] ⚠ --date={date_arg} 早于现有库最新交易日 {meta_latest}："
                  "boards 只会写最新那天，六格会因日期不符拒绝落盘。要补历史日请 --skip boards。")
    elif meta_latest:
        date, date_src = meta_latest, "来自现有 amv_board.db::store_meta.latest_date（boards 跑完后会重取）"
    else:
        date, date_src = "", "待 boards 取数后确定"

    # ---- 预检：boards 跳过但库不在 → 立刻失败，别等
    if "boards" in skip and not boards_db.is_file():
        print(_Color.red("[daily_update] --skip boards 但 "
                         f"{boards_db} 不存在：没有板块库，六格无从谈起。"))
        return 1
    if "sentiment" not in skip and "six" not in skip and not date and "boards" in skip:
        print("[daily_update] 既跳过 boards 又没有可用日期：无法定位交易日。")
        return 1

    py = args.python
    # ---- 板块源：auto/ths/eltdx（ths 缺凭据/缺脚本时硬报错，不静默降级）
    if "boards" in skip:
        board_src, board_src_note, board_warn = "", "boards 已跳过（沿用现有板块库）", ""
    else:
        try:
            board_src, board_src_note, board_warn = _resolve_board_source(
                args.board_source, args.ths_key_file)
        except SystemExit as exc:
            print(_Color.red(str(exc)))
            return 2
    if board_warn:
        print(_Color.yellow(f"[板块源] ⚠ {board_warn}"))
    if board_src == "ths":
        print(_Color.yellow(
            "[板块源] ⚠ THS 只出板块清单（ths_board.db）；份额与板块涨跌幅由 sector 步用成分股合成"
            "（pct 为成交额加权合成值，不是官方板块指数）。"))

    print(f"panel-v2 每日更新 · {datetime.now():%Y-%m-%d %H:%M:%S}")
    print(f"  data-dir   : {data_dir}")
    print(f"  panel-dir  : {panel_dir}")
    print(f"  pool-dir   : {pool_dir}")
    print(f"  python     : {py}")
    print(f"  板块源     : {board_src_note}（--board-source {args.board_source}）")
    print(f"  目标交易日 : {date or '（待定）'}  · {date_src}")
    print(f"  跳过步骤   : {', '.join(skip) if skip else '无'}")
    if caliber_note:
        print(f"  口径说明   : {caliber_note}（来自 --caliber-note）")
    elif caliber_meta:
        print(f"  口径说明   : {caliber_meta}（来自 amv_board.db::store_meta）")
    else:
        print("  口径说明   : 库里没有 store_meta.caliber，六格不传 --caliber-note（meta.caliber_note 留空）")
    print(f"  dry-run    : {'是（只打印命令，不执行、不落盘）' if args.dry_run else '否'}")
    print()

    active_steps: List[str] = list(STEPS)
    if args.with_daxiao and "daxiao" not in active_steps:
        active_steps.append("daxiao")

    # ---- dry-run：打印每一步将做什么
    if args.dry_run:
        for i, name in enumerate(active_steps, 1):
            print(f"[{i}/{len(active_steps)}] {name} · {STEP_TITLE[name]}")
            if name in skip:
                print("    · 跳过（--skip）")
                continue
            if name == "sector" and board_src == "eltdx" and "boards" not in skip:
                print("    · 跳过（eltdx 源：份额已由 boards 一步写入，不重复算）")
                continue
            cmd = _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note,
                           board_src=board_src, key_file=args.ths_key_file,
                           with_daxiao_full=bool(args.with_daxiao))
            print("    将要执行:")
            print("      " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
            if name == "score" and PERFECT_CHART_PY.is_file() and _has_np_pd():
                pc_cmd = [
                    py, str(PERFECT_CHART_PY),
                    "--data-dir", str(data_dir),
                    "--out-dir", str(data_dir / "panel_v2" / "perfect_chart"),
                ] + (["--date", date] if date else [])
                print("      " + " ".join(f'"{c}"' if " " in c else c for c in pc_cmd) + "  # 完美图子步（失败隔离）")
            prods = _products(name, date, data_dir, panel_dir, pool_dir)
            print("    将写产物:")
            for p in prods:
                exists = p.exists()
                print(f"      {_rel(p)}" + (f"   （已存在，{_mtime(p)}，将被更新）" if exists else "   （新建）"))
            print(f"    单步超时: {int(args.timeout)}s")
            print()
        results = [Step(name, [], status=(SKIPPED if name in skip else DRY)) for name in active_steps]
        dry_label = _board_label(data_dir, board_src, skipped="boards" in skip)
        _print_summary(results, date, data_dir, panel_dir, pool_dir, dry_run=True, log_path=None,
                       board_label=dry_label)
        print(_Color.dim("（dry-run：以上命令一条都没执行，没碰任何文件）"))
        return 0

    # ---- 真跑
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_start = time.time()
    log_path = log_dir / f"daily_update_{run_id}.log"
    results: List[Step] = []
    blocked = ""

    try:
        for i, name in enumerate(active_steps, 1):
            print(f"[{i}/{len(active_steps)}] {name} · {STEP_TITLE[name]}")
            if name in skip:
                results.append(Step(name, [], status=SKIPPED, note="--skip"))
                print("    跳过（--skip）\n")
                continue
            if name == "sector" and board_src == "eltdx" and "boards" not in skip:
                results.append(Step(name, [], status=SKIPPED, note="eltdx 源已由 boards 写入份额"))
                print("    跳过（eltdx 源：份额已由 boards 一步写入）\n")
                continue
            if blocked:
                results.append(Step(name, [], status=SKIPPED, note=f"前置失败：{blocked}"))
                print(f"    跳过（前置 {blocked} 失败）\n")
                continue
            if name == "six" and not date:
                results.append(Step(name, [], status=FAILED, note="没有目标交易日"))
                print("    失败：确定不了目标交易日\n")
                blocked = "six"
                continue

            cmd = _cmd_for(name, py, date, data_dir, panel_dir, pool_dir, caliber_note,
                           board_src=board_src, key_file=args.ths_key_file,
                           with_daxiao_full=bool(args.with_daxiao))
            step = Step(name, cmd)
            print("    cmd: " + " ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
            step_start = time.time()
            _run_step(step, log_path, args.timeout, args.quiet)
            step.products = _products(name, date, data_dir, panel_dir, pool_dir)

            if name == "boards":
                if step.exit_code != 0:
                    step.status = FAILED
                    step.note = step.note or f"退出码 {step.exit_code}"   # 超时等已有原因的不覆盖
                    blocked = "boards"
                else:
                    step.status = OK
                    new_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
                    if not date_arg and new_latest:
                        date = new_latest
                    elif date_arg and new_latest and new_latest != date_arg:
                        step.note = f"落库最新 {new_latest} ≠ 目标 {date_arg}"
                    if not caliber_note:
                        caliber_note = _store_meta(boards_db, "caliber") or None
                    # 清单齐不等于下游能跑：份额序列 + sector_temp 必须到位
                    ok, why = _board_series_ok(data_dir, panel_dir, date or new_latest, board_src,
                                               since=step_start)
                    if not ok:
                        step.status = FAILED
                        step.note = why
                        blocked = "boards"
            elif name == "sector":
                if step.exit_code != 0:
                    step.status = FAILED
                    step.note = step.note or f"退出码 {step.exit_code}"
                    blocked = "sector"
                else:
                    step.status = OK
                    # THS 路的份额步是唯一能定交易日的地方（清单不带日期）
                    new_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
                    if not date and new_latest:
                        date = new_latest
                        date_src = "来自 sector 步写入的 store_meta.latest_date"
                    if not caliber_note:
                        caliber_note = _store_meta(boards_db, "caliber") or None
                    ok, why = _sector_ok(data_dir, panel_dir, date)
                    if not ok:
                        step.status = FAILED
                        step.note = why
                        blocked = "sector"
            elif name == "amv":
                used_ths_fallback = False
                if step.exit_code != 0 and board_src == "ths" and (data_dir / "ths_board.db").is_file():
                    has_l2 = _ro_query(boards_db, "select count(*) from sector_daily where level='L2'")
                    if not has_l2 and SECTORS_PY.is_file():
                        print("    · AMV 未落库，尝试用 build_sector_daily.py 从 ths_board.db 兜底合成份额序列…", flush=True)
                        fb_cmd = [py, str(SECTORS_PY), "--data-dir", str(data_dir), "--panel-dir", str(panel_dir)]
                        fb_step = Step("sector", fb_cmd)
                        _run_step(fb_step, log_path, args.timeout, args.quiet)
                        step.elapsed += fb_step.elapsed
                        used_ths_fallback = (fb_step.exit_code == 0)

                l2_cnt = _ro_query(boards_db, "select count(*) from sector_daily where level='L2'")
                if not l2_cnt:
                    step.status = FAILED
                    step.note = (step.note or f"退出码 {step.exit_code}") + " · 核心库 amv_board.db 未生成"
                    blocked = "amv"
                else:
                    new_latest = _safe_norm_date(_store_meta(boards_db, "latest_date"))
                    if not date_arg and new_latest:
                        date = new_latest
                    amv_cal = _store_meta(boards_db, "caliber")
                    if amv_cal and not args.caliber_note:
                        caliber_note = amv_cal
                    if step.exit_code == 0:
                        step.status = OK
                    else:
                        step.status = DEGRADED
                        suffix = " · 已由 THS 成分份额兜底合成" if used_ths_fallback else " · 沿用已有份额口径继续"
                        step.note = (step.note or f"退出码 {step.exit_code}") + suffix
            elif name == "six":
                if step.exit_code == 0:
                    step.status = OK
                    dated = panel_dir / f"review_six_cells_{_date8(date)}.json"
                    step.note = _six_hits(dated)
                else:
                    step.status = FAILED
                    step.note = step.note or f"退出码 {step.exit_code}"
            else:
                if step.exit_code == 0:
                    step.status = OK
                else:
                    step.status = DEGRADED
                    step.note = (step.note or f"退出码 {step.exit_code}") + " · 可选步降级，主链继续"
                if name == "score" and PERFECT_CHART_PY.is_file() and _has_np_pd():
                    pc_cmd = [
                        py, str(PERFECT_CHART_PY),
                        "--data-dir", str(data_dir),
                        "--out-dir", str(data_dir / "panel_v2" / "perfect_chart"),
                    ] + (["--date", date] if date else [])
                    pc_step = Step("perfect_chart", pc_cmd)
                    print("    · 级联纯量价完美图初筛（失败隔离）…", flush=True)
                    _run_step(pc_step, log_path, args.timeout, args.quiet)
                    step.elapsed += pc_step.elapsed
                    if pc_step.exit_code != 0:
                        pc_msg = pc_step.note or f"退出码 {pc_step.exit_code}"
                        step.note = (step.note + "；" if step.note else "") + f"完美图子步降级({pc_msg})"

            tag = {OK: "OK", DEGRADED: "降级", FAILED: "失败", SKIPPED: "跳过"}[step.status]
            print(f"    → {tag}  {_fmt_secs(step.elapsed)}  {step.note}\n", flush=True)
            results.append(step)
    except KeyboardInterrupt:
        print("\n[daily_update] 收到中断，已停止。前面的步骤产物仍按各自脚本的原子写入规则留在盘上。")
        return 130

    board_lbl = _board_label(data_dir, board_src, skipped="boards" in skip)
    boards_row = next((r for r in results if r.name == "boards"), None)
    if boards_row is not None and boards_row.status == FAILED:
        board_lbl = f"{board_src or 'eltdx'} · 未落库"
    _print_summary(results, date, data_dir, panel_dir, pool_dir, dry_run=False, log_path=log_path,
                   board_label=board_lbl, run_start=run_start)

    failed_required = [r for r in results if r.status == FAILED and (REQUIRED[r.name] or r.name == "amv")]
    degraded = [r for r in results if r.status == DEGRADED]
    if failed_required:
        print(_Color.red(f"退出码 1：必需步失败（{', '.join(r.name for r in failed_required)}）"))
        return 1
    if degraded:
        print(_Color.yellow(f"退出码 0（含降级：{', '.join(r.name for r in degraded)}）—— 六格已落盘，但输入不完整"))
        return 0
    skip_n = sum(1 for r in results if r.status == SKIPPED)
    print("退出码 0：" + ("全链成功" if skip_n == 0 else f"无失败步骤（跳过 {skip_n} 步）"))
    return 0


def _print_summary(results: Sequence[Step], date: str, data_dir: Path, panel_dir: Path,
                   pool_dir: Path, dry_run: bool, log_path: Optional[Path],
                   board_label: str = "—", run_start: float = 0.0) -> None:
    head = ("步骤", "状态", "耗时", "板块源", "产物路径", "备注")
    rows: List[Tuple[str, str, str, str, str, str]] = []
    for r in results:
        status_cell = r.status
        if r.status == DEGRADED:
            status_cell = "降级"                              # 下面统一上色
        tier = board_label if r.name == "boards" else "—"
        if r.status == SKIPPED:
            prod = "—"
        elif dry_run:
            prod = _rel(_products(r.name, date, data_dir, panel_dir, pool_dir)[0])
        else:
            prods = [p for p in r.products if p.exists()]
            if not prods:
                prod = "（无产物）"
            else:
                prod = _rel(prods[0]) + (f" 等 {len(prods)} 个" if len(prods) > 1 else "")
        rows.append((r.name, status_cell, _fmt_secs(r.elapsed) if not dry_run else "—",
                     tier if r.name == "boards" else "—", prod, r.note))

    widths = [max(_w(head[i]), max((_w(row[i]) for row in rows), default=0)) for i in range(6)]
    line = "  ".join(_pad(head[i], widths[i]) for i in range(6)).rstrip()
    print("== 汇总 ==")
    print(line)
    print("  ".join("-" * widths[i] for i in range(6)))
    for row in rows:
        cells = [_pad(row[i], widths[i]) for i in range(6)]
        status = row[1]
        if status == DEGRADED:
            cells[1] = _Color.yellow(_pad("[降级]", widths[1]))
        elif status == FAILED:
            cells[1] = _Color.red(_pad(status, widths[1]))
        print(("  ".join(cells)).rstrip())

    total = sum(r.elapsed for r in results)
    ok_n = sum(1 for r in results if r.status == OK)
    print()
    print(f"总耗时 {_fmt_secs(total)} · 步骤 {ok_n}/{len(results)} 成功"
          + (f" · 降级 {sum(1 for r in results if r.status == DEGRADED)}" if any(r.status == DEGRADED for r in results) else "")
          + (f" · 跳过 {sum(1 for r in results if r.status == SKIPPED)}" if any(r.status == SKIPPED for r in results) else "")
          + (f" · 板块源 {board_label}" if board_label and board_label != "—" else ""))
    if not dry_run and date:
        six = next((r for r in results if r.name == "six" and r.status in (OK, DEGRADED)), None)
        if six:
            print(f"六格命中：{six.note}")

    # 产物明细：时间戳是「跑成功没有」最直接的证据
    detail: List[str] = []
    for r in results:
        if r.status == SKIPPED or not r.products:
            continue
        for p in r.products:
            if not p.exists():
                mark = "  ← 缺"
            elif run_start and p.stat().st_mtime < run_start - 1:
                mark = "  ← 本次未更新（旧文件）"
            else:
                mark = ""
            detail.append(f"  [{r.name}] {_rel(p)}   {_mtime(p)}{mark}")
    if detail:
        print("\n产物明细")
        for line_ in detail:
            print(line_)
    if log_path is not None:
        print(f"\n运行日志：{log_path}")
    if date:
        print(f"目标交易日：{date}")


if __name__ == "__main__":
    sys.exit(main())

