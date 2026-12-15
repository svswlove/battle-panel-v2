# -*- coding: utf-8 -*-
"""emotion 插件 · 取数层 v2.0（只读；不写生产数据、盘中走 LiveQuoteHub、回放态严格隔离）。

## 数据源与降级策略

1. **主路径（v2.0 沪深非 ST 现算）**：
   - `track_pool.db::kline`（走 `(ts_code, trade_date)` 主键分批查询近 `max(history_days+40, 105)` 日）；
   - `stock_names.json`（`ctx.json_read("stock_names")`）：限定沪深 A 股白名单，显式剔 `ST`/`退`，
     盘中额外剔 `N`/`C` 前缀新股；
   - `track_pool.db::corp_action`（优先 `(prev_close - c) / m`）→ `factor` → 无表降级用前日 `close`；
   - `track_pool.db::sentiment`（可选）：仅用于合并已有规则 `stage`/`stage_note`，缺失时由 `calc.infer_stage` 兜底；
   - 盘中实时叠加：经 `app.shared.live_overlay` + `ctx.quotes.live_snapshot()` 现算当日实时点（回放态禁用）。
2. **高速缓存**：
   - 进程内 `_MEM_CACHE` + 磁盘 `ctx.cache_read/write("daily_stats_v2")`（落 `data/panel_v2/_cache/emotion/`），
     按 `(max_kline_date, names_sig, db_stat)` 自动失效；热请求 `<20ms`；
   - 时光机回放态（`is_replay()`）严禁读写任何实时缓存，且所有查询严格按 `daily_watermark` 截断。
3. **旧库优雅兼容**：
   - 若 `track_pool.db` 无 `kline` 表或 `kline` 无有效沪深日线（如纯合成 `sentiment` 表的老单测），
     自动回退到既有 `sentiment` + `xiaoshi_cache` 涨停池路径（保留全部边界修复）。
"""
from __future__ import annotations

import datetime as _dt
import importlib.util as _ilu
import json
import os
import re
import sys
import threading
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from app.core import paths
from app.core.contract import get_sim_context, is_replay
from app.shared import live_overlay


def _load_sibling(mod_name: str, alias: str) -> Any:
    """兄弟模块三级导入兜底（兼容包导入、sys.path 导入与 core 按文件加载）。"""
    try:
        if mod_name == "engine":
            from . import engine as _m  # type: ignore
            return _m
        if mod_name == "calc":
            from . import calc as _m  # type: ignore
            return _m
    except ImportError:  # pragma: no cover - core 按文件加载时走这里
        pass
    try:
        return __import__(f"app.plugins.emotion.{mod_name}", fromlist=[mod_name])
    except ImportError:  # pragma: no cover - 脱离包结构时按路径加载
        here = Path(__file__).resolve().parent
        spec = _ilu.spec_from_file_location(alias, here / f"{mod_name}.py")
        if spec is None or spec.loader is None:
            raise ImportError(f"无法加载 emotion 插件的 {mod_name} 模块")
        mod = _ilu.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod


engine = _load_sibling("engine", "_panel_v2_emotion_engine")
calc = _load_sibling("calc", "_panel_v2_emotion_calc")

#: 涨停池/梯队缓存目录（旧回退路径只读）
CACHE_DIRNAME = "xiaoshi_cache"
LIMITUP_RE = re.compile(r"hithink_(\d{8})_limitup\.json$")
LADDER_RE = re.compile(r"hithink_(\d{8})_ladder\.json$")
SECTOR_LADDER_RE = re.compile(r"sector_ladder_(\d{8})\.json$")

#: 旧回退路径：参与推算的历史板块（2~5 板晋级率）
PROMOTION_LEVELS = (2, 3, 4, 5)
#: 晋级率小样本下限（与 engine 同值；分母 < 该值不给分）
MIN_PROMOTION_SAMPLE = engine.MIN_PROMOTION_SAMPLE

#: 磁盘缓存文件名（走 ctx.cache_read / ctx.cache_write）
DISK_CACHE_NAME = "daily_stats_v2"
CACHE_SCHEMA_VERSION = 3
PK_BATCH_SIZE = 500
_ANCHOR_CODES: Tuple[str, ...] = (
    "000001.SH",
    "000001.SZ",
    "600519.SH",
    "600000.SH",
    "300750.SZ",
)

#: 文件/现算进程内缓存
CACHE_TTL_S = 180.0
_FILE_CACHE: Dict[str, Any] = {}
_DAILY_MEM_CACHE: Dict[str, Any] = {}
_NAMES_MEM_CACHE: Dict[str, Any] = {}

#: 回放态专用只读内存缓存（按 watermark_d8 隔离，绝不读写实盘缓存/磁盘，零未来泄露）
_REPLAY_CACHE_LOCK = threading.RLock()
_REPLAY_MEM_MAX = 16
_REPLAY_MEM_CACHE: "OrderedDict[Tuple[Any, ...], Dict[str, Any]]" = OrderedDict()
_REPLAY_FILE_CACHE: "OrderedDict[Tuple[Any, ...], Any]" = OrderedDict()


def cache_dir() -> Path:
    """涨停池缓存目录。调用时求值，便于测试 monkeypatch。"""
    return Path(paths.SUMMER_TOOLS_DIR) / CACHE_DIRNAME


def panel_dir() -> Path:
    """`data/panel` 目录（板块梯队产物所在）。调用时求值。"""
    return Path(paths.DATA_DIR) / "panel"


def _dir_signature(base: Path, pattern: "re.Pattern[str]") -> Tuple[Any, ...]:
    """目录签名：命中文件数 + 最大 mtime。文件增删或改写即视为过期。"""
    if not base.is_dir():
        return (0, 0.0)
    count, newest = 0, 0.0
    for name in os.listdir(base):
        if not pattern.search(name):
            continue
        count += 1
        try:
            newest = max(newest, (base / name).stat().st_mtime)
        except OSError:
            continue
    return (count, round(newest, 3))


def _sim_watermark() -> Tuple[bool, str]:
    """回放态返回 `(True, daily_watermark)`；实盘态返回 `(False, "")`。"""
    if not is_replay():
        return False, ""
    sc = get_sim_context()
    wm = str(getattr(sc, "daily_watermark", "") or "").replace("-", "")[:8]
    return True, (wm if len(wm) == 8 and wm.isdigit() else "")


def _read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- stock_names

def _load_stock_names_bundle(ctx: Any = None) -> Tuple[Dict[str, str], str, Dict[str, str], List[str]]:
    """加载沪深 A 股名称表、内容签名、非 ST 过滤表及排序代码列表（进程内按 stat 缓存）。"""
    raw: Any = None
    file_sig: Optional[Tuple[str, int, int]] = None
    sn_path = paths.json_path("stock_names")
    if sn_path is not None:
        try:
            p = Path(sn_path).resolve()
            if p.is_file():
                st = p.stat()
                file_sig = (str(p), int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            file_sig = None

    # 仅在真实未 monkeypatch 的 ctx（或 ctx=None）且文件 stat 匹配时复用进程内解析缓存
    jread_fn = getattr(ctx, "json_read", None) if ctx is not None else None
    cls_jread = getattr(type(ctx), "json_read", None) if ctx is not None else None
    unpatched_ctx = (
        ctx is None
        or (type(ctx).__name__ == "PluginContext" and getattr(jread_fn, "__func__", None) is cls_jread)
    )
    use_stat_cache = file_sig is not None and unpatched_ctx
    if use_stat_cache:
        cached = _NAMES_MEM_CACHE.get("bundle")
        if cached is not None and cached[0] == file_sig:
            return cached[1]

    if ctx is not None:
        jread = getattr(ctx, "json_read", None)
        if callable(jread):
            try:
                raw = jread("stock_names")
            except Exception:  # noqa: BLE001 - 缺失/未声明/损坏均降级
                raw = None
    elif sn_path is not None and Path(sn_path).is_file():
        raw = _read_json(Path(sn_path))

    names_map = calc.parse_stock_names(raw)
    if not names_map:
        res: Tuple[Dict[str, str], str, Dict[str, str], List[str]] = ({}, "empty", {}, [])
    else:
        raw_sig = "|".join(f"{k}:{names_map[k]}" for k in sorted(names_map))
        crc = zlib.crc32(raw_sig.encode("utf-8")) & 0xFFFFFFFF
        names_sig = f"{len(names_map)}:{crc:08x}"
        eligible_names = calc.filter_eligible_names(names_map, exclude_nc=False)
        eligible_codes = sorted(eligible_names.keys())
        res = (names_map, names_sig, eligible_names, eligible_codes)

    if use_stat_cache:
        _NAMES_MEM_CACHE["bundle"] = (file_sig, res)
    return res


def _load_stock_names(ctx: Any = None) -> Tuple[Dict[str, str], str]:
    """加载沪深 A 股名称表 `{ts_code: name}` 及稳定内容签名。缺失时优雅返回空表。"""
    names_map, names_sig, _, _ = _load_stock_names_bundle(ctx)
    return names_map, names_sig


# ---------------------------------------------------------------- SQLite 探测

def _existing_tables(conn) -> Set[str]:
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        ).fetchall()
        return {str(r[0]) for r in rows if r and r[0]}
    except Exception:  # noqa: BLE001
        return set()


def _table_columns_info(conn, table_name: str) -> Dict[str, str]:
    """返回 `{列名: 声明类型大写}`。"""
    try:
        rows = conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
        return {str(r[1]): str(r[2] or "").upper() for r in rows}
    except Exception:  # noqa: BLE001
        return {}


def _db_file_sig(conn) -> Optional[Tuple[str, int, int]]:
    """提取 SQLite 主库文件签名 `(path, mtime_ns, size)`；内存库返回 None。"""
    try:
        for _seq, name, db_file in conn.execute("PRAGMA database_list"):
            if name == "main" and db_file:
                p = Path(db_file).resolve()
                if p.is_file():
                    st = p.stat()
                    return (str(p), int(st.st_mtime_ns), int(st.st_size))
    except Exception:  # noqa: BLE001
        return None
    return None


def _probe_kline_calendar(
    conn,
    eligible_codes: Sequence[str],
    *,
    wm8: str = "",
) -> Tuple[List[str], Optional[str], Optional[str]]:
    """零全表扫探测 `kline` 交易日历、库最早日 `db_min_date` 与最新日 `max_kline_date`。"""
    candidates: List[str] = []
    seen_cand: Set[str] = set()

    def _add_cand(code: str) -> None:
        if code and code not in seen_cand:
            seen_cand.add(code)
            candidates.append(code)

    for a in _ANCHOR_CODES:
        _add_cand(a)

    # 极小测试库（<= 80 只）直接全量探测以覆盖任意自定义代码；生产 5000+ 库只采前 8 只补充
    sample_limit = len(eligible_codes) if len(eligible_codes) <= 80 else 8
    for c in eligible_codes[:sample_limit]:
        _add_cand(c)

    cal_set: Set[str] = set()
    hits = 0
    max_hits = 80 if len(eligible_codes) <= 80 else 3

    for code in candidates:
        if wm8:
            rows = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date ASC",
                (code, wm8),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? ORDER BY trade_date ASC",
                (code,),
            ).fetchall()
        if rows:
            for r in rows:
                d8 = calc.normalize_date8(r[0])
                if d8:
                    cal_set.add(d8)
            hits += 1
            if hits >= max_hits:
                break

    # 若预设锚点均未命中（例如无 stock_names 且代码非标准锚点的合成库），走主键 B-tree 跳转采 6 只代码
    if not cal_set:
        cur_code = ""
        for _ in range(6):
            row = conn.execute(
                "SELECT ts_code FROM kline WHERE ts_code > ? ORDER BY ts_code ASC LIMIT 1",
                (cur_code,),
            ).fetchone()
            if not row:
                break
            cur_code = str(row[0])
            if wm8:
                rows = conn.execute(
                    "SELECT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date ASC",
                    (cur_code, wm8),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT trade_date FROM kline WHERE ts_code = ? ORDER BY trade_date ASC",
                    (cur_code,),
                ).fetchall()
            for r in rows:
                d8 = calc.normalize_date8(r[0])
                if d8:
                    cal_set.add(d8)

    if not cal_set:
        return [], None, None
    dates = sorted(cal_set)
    return dates, dates[0], dates[-1]


# ---------------------------------------------------------------- kline 主键高速取数

def _probe_max_kline_date(
    conn,
    eligible_codes: Sequence[str],
    *,
    wm8: str = "",
) -> Optional[str]:
    """O(log N) 极速探测最新交易日（<0.3ms），供热缓存校验跳过全量日历扫描。"""
    candidates: List[str] = list(_ANCHOR_CODES)
    for c in eligible_codes[:4]:
        if c not in candidates:
            candidates.append(c)
    best: Optional[str] = None
    hits = 0
    for code in candidates:
        if wm8:
            row = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? "
                "ORDER BY trade_date DESC LIMIT 1",
                (code, wm8),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? ORDER BY trade_date DESC LIMIT 1",
                (code,),
            ).fetchone()
        if row and row[0]:
            d8 = calc.normalize_date8(row[0])
            if d8 and (best is None or d8 > best):
                best = d8
            hits += 1
            if hits >= 2:
                break
    return best


def _load_kline_bars(
    conn,
    eligible_codes: Sequence[str],
    start_date: str,
    *,
    wm8: str = "",
) -> Dict[str, List[Tuple[str, Any, Any, Any, Any]]]:
    """从 `kline` 加载日线。有 `stock_names` 白名单时走 `(ts_code, trade_date)` 主键分批查。"""
    bars: Dict[str, List[Tuple[str, Any, Any, Any, Any]]] = {}
    old_rf = getattr(conn, "row_factory", None)
    try:
        conn.row_factory = None
    except Exception:  # noqa: BLE001
        old_rf = None
    try:
        if eligible_codes:
            for i in range(0, len(eligible_codes), PK_BATCH_SIZE):
                batch = eligible_codes[i: i + PK_BATCH_SIZE]
                ph = ",".join("?" * len(batch))
                if wm8:
                    sql = (
                        f"SELECT ts_code, trade_date, open, high, close FROM kline "
                        f"WHERE ts_code IN ({ph}) AND trade_date >= ? AND trade_date <= ?"
                    )
                    params: Tuple[Any, ...] = (*batch, start_date, wm8)
                else:
                    sql = (
                        f"SELECT ts_code, trade_date, open, high, close FROM kline "
                        f"WHERE ts_code IN ({ph}) AND trade_date >= ?"
                    )
                    params = (*batch, start_date)
                for ts_code, td, o, h, c in conn.execute(sql, params):
                    d8 = td if (type(td) is str and len(td) == 8) else calc.normalize_date8(td)
                    if d8:
                        lst = bars.get(ts_code)
                        if lst is None:
                            bars[ts_code] = [(d8, o, h, None, c)]
                        else:
                            lst.append((d8, o, h, None, c))
        else:
            if wm8:
                sql = (
                    "SELECT ts_code, trade_date, open, high, close FROM kline "
                    "WHERE trade_date >= ? AND trade_date <= ?"
                )
                params = (start_date, wm8)
            else:
                sql = (
                    "SELECT ts_code, trade_date, open, high, close FROM kline "
                    "WHERE trade_date >= ?"
                )
                params = (start_date,)
            for ts_code, td, o, h, c in conn.execute(sql, params):
                code = str(ts_code)
                if not calc.is_hs_a_share(code):
                    continue
                d8 = td if (type(td) is str and len(td) == 8) else calc.normalize_date8(td)
                if d8:
                    lst = bars.get(code)
                    if lst is None:
                        bars[code] = [(d8, o, h, None, c)]
                    else:
                        lst.append((d8, o, h, None, c))
    finally:
        if old_rf is not None:
            try:
                conn.row_factory = old_rf
            except Exception:  # noqa: BLE001
                pass
    # 保证每只股票组内按日期升序（PK 扫描大多已升序，Timsort O(N) 几乎零开销）
    for lst in bars.values():
        if len(lst) > 1:
            lst.sort(key=lambda x: x[0])
    return bars


def _probe_ipo_first_dates(
    conn,
    bars_by_code: Mapping[str, Sequence[Tuple[str, Any, Any, Any, Any]]],
    *,
    db_min_date: Optional[str],
    wm8: str = "",
) -> Tuple[Dict[str, str], Dict[str, int]]:
    """极速探测疑似新股在库内的真实首棒日与窗前交易日数（`LIMIT 5` 主键点查，~1ms）。"""
    if not bars_by_code or not db_min_date:
        return {}, {}
    window_min = min(b[0][0] for b in bars_by_code.values() if b)
    if len(bars_by_code) <= 100:
        suspects = list(bars_by_code.keys())
    else:
        suspects = [code for code, b in bars_by_code.items() if b and b[0][0] > window_min]

    first_dates: Dict[str, str] = {}
    prior_counts: Dict[str, int] = {}
    for code in suspects:
        first_in_win = bars_by_code[code][0][0]
        if wm8:
            rows = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? "
                "ORDER BY trade_date ASC LIMIT 5",
                (code, wm8),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT trade_date FROM kline WHERE ts_code = ? ORDER BY trade_date ASC LIMIT 5",
                (code,),
            ).fetchall()
        if not rows:
            continue
        early = [calc.normalize_date8(r[0]) for r in rows if calc.normalize_date8(r[0])]
        if not early:
            continue
        first_dates[code] = early[0]
        prior_counts[code] = sum(1 for d in early if d < first_in_win)
    return first_dates, prior_counts


def _load_ex_dividend_data(
    conn,
    tables: Set[str],
    eligible_codes: Sequence[str],
    start_date: str,
    *,
    wm8: str = "",
) -> Tuple[
    Optional[Dict[str, List[Tuple[str, float, float]]]],
    Optional[Dict[str, Dict[str, Tuple[float, float]]]],
    str,
]:
    """按 `corp_action`（优先）→ `factor` → 降级无表顺序加载除权除息参数。"""
    if "corp_action" in tables:
        cols = _table_columns_info(conn, "corp_action")
        date_col = "event_date" if "event_date" in cols else ("ex_date" if "ex_date" in cols else None)
        if date_col and {"ts_code", "m", "c"}.issubset(cols):
            is_int = "INT" in cols.get(date_col, "")
            s_param: Any = int(start_date) if is_int else str(start_date)
            if wm8:
                e_param: Any = int(wm8) if is_int else str(wm8)
                sql = (
                    f'SELECT ts_code, "{date_col}", m, c FROM corp_action '
                    f'WHERE "{date_col}" >= ? AND "{date_col}" <= ? ORDER BY ts_code, "{date_col}"'
                )
                rows = conn.execute(sql, (s_param, e_param)).fetchall()
            else:
                sql = (
                    f'SELECT ts_code, "{date_col}", m, c FROM corp_action '
                    f'WHERE "{date_col}" >= ? ORDER BY ts_code, "{date_col}"'
                )
                rows = conn.execute(sql, (s_param,)).fetchall()
            ca_map: Dict[str, List[Tuple[str, float, float]]] = {}
            for ts_code, ed, m, c in rows:
                code = str(ts_code)
                if not calc.is_hs_a_share(code):
                    continue
                d8 = calc.normalize_date8(ed)
                mv = calc._as_float(m)
                cv = calc._as_float(c)
                if d8 and mv is not None and mv > 0.0 and cv is not None:
                    ca_map.setdefault(code, []).append((d8, mv, cv))
            return ca_map, None, "corp_action"

    if "factor" in tables:
        cols = _table_columns_info(conn, "factor")
        if {"ts_code", "trade_date", "qfq_scale", "qfq_offset"}.issubset(cols):
            fac_map: Dict[str, Dict[str, Tuple[float, float]]] = {}
            if eligible_codes:
                for i in range(0, len(eligible_codes), PK_BATCH_SIZE):
                    batch = eligible_codes[i: i + PK_BATCH_SIZE]
                    ph = ",".join("?" * len(batch))
                    if wm8:
                        sql = (
                            f"SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor "
                            f"WHERE ts_code IN ({ph}) AND trade_date >= ? AND trade_date <= ?"
                        )
                        params: Tuple[Any, ...] = (*batch, start_date, wm8)
                    else:
                        sql = (
                            f"SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor "
                            f"WHERE ts_code IN ({ph}) AND trade_date >= ?"
                        )
                        params = (*batch, start_date)
                    for ts_code, td, sc, off in conn.execute(sql, params):
                        d8 = calc.normalize_date8(td)
                        sv = calc._as_float(sc)
                        ov = calc._as_float(off)
                        if d8 and sv is not None and sv > 0.0 and ov is not None:
                            fac_map.setdefault(str(ts_code), {})[d8] = (sv, ov)
            else:
                if wm8:
                    sql = (
                        "SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor "
                        "WHERE trade_date >= ? AND trade_date <= ?"
                    )
                    params = (start_date, wm8)
                else:
                    sql = (
                        "SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor "
                        "WHERE trade_date >= ?"
                    )
                    params = (start_date,)
                for ts_code, td, sc, off in conn.execute(sql, params):
                    code = str(ts_code)
                    if not calc.is_hs_a_share(code):
                        continue
                    d8 = calc.normalize_date8(td)
                    sv = calc._as_float(sc)
                    ov = calc._as_float(off)
                    if d8 and sv is not None and sv > 0.0 and ov is not None:
                        fac_map.setdefault(code, {})[d8] = (sv, ov)
            return None, fac_map, "factor"

    return None, None, "none"


def _load_sentiment_stages(conn, tables: Set[str], *, wm8: str = "") -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    """若 `sentiment` 表存在，仅取其规则判定的 `stage`/`stage_note`（优先保留）。"""
    if "sentiment" not in tables:
        return {}
    cols = _table_columns_info(conn, "sentiment")
    if not {"trade_date", "ts", "stage"}.issubset(cols):
        return {}
    has_note = "stage_note" in cols
    sel = "trade_date, stage, stage_note" if has_note else "trade_date, stage, NULL"
    try:
        if wm8:
            rows = conn.execute(
                f"SELECT {sel} FROM sentiment WHERE ts='close' AND trade_date <= ? ORDER BY trade_date",
                (wm8,),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {sel} FROM sentiment WHERE ts='close' ORDER BY trade_date"
            ).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for td, st, note in rows:
        d8 = calc.normalize_date8(td)
        if d8 and st:
            out[d8] = (str(st), None if note is None else str(note))
    return out


# ---------------------------------------------------------------- 缓存读写（仅实盘态）

def _cache_matches(
    doc: Any,
    *,
    max_kline_date: str,
    names_sig: str,
    db_sig: Tuple[str, int, int],
    need_days: int,
) -> bool:
    if not isinstance(doc, dict):
        return False
    return (
        doc.get("schema") == CACHE_SCHEMA_VERSION
        and doc.get("max_kline_date") == max_kline_date
        and doc.get("names_sig") == names_sig
        and doc.get("db_file") == db_sig[0]
        and doc.get("db_mtime_ns") == db_sig[1]
        and doc.get("db_size") == db_sig[2]
        and int(doc.get("need_days") or 0) >= need_days
        and isinstance(doc.get("days"), list)
    )


def _read_daily_cache(
    ctx: Any,
    *,
    max_kline_date: str,
    names_sig: str,
    db_sig: Optional[Tuple[str, int, int]],
    need_days: int,
) -> Optional[Dict[str, Any]]:
    if db_sig is None:
        return None
    mem = _DAILY_MEM_CACHE.get(DISK_CACHE_NAME)
    if _cache_matches(
        mem,
        max_kline_date=max_kline_date,
        names_sig=names_sig,
        db_sig=db_sig,
        need_days=need_days,
    ):
        return mem

    if ctx is not None:
        cread = getattr(ctx, "cache_read", None)
        if callable(cread):
            try:
                disk = cread(DISK_CACHE_NAME)
            except Exception:  # noqa: BLE001
                disk = None
            if _cache_matches(
                disk,
                max_kline_date=max_kline_date,
                names_sig=names_sig,
                db_sig=db_sig,
                need_days=need_days,
            ):
                _DAILY_MEM_CACHE[DISK_CACHE_NAME] = disk
                return disk
    return None


def _write_daily_cache(ctx: Any, doc: Dict[str, Any], db_sig: Optional[Tuple[str, int, int]]) -> None:
    if db_sig is None:
        return
    _DAILY_MEM_CACHE[DISK_CACHE_NAME] = doc
    if ctx is not None:
        cwrite = getattr(ctx, "cache_write", None)
        if callable(cwrite):
            try:
                cwrite(DISK_CACHE_NAME, doc)
            except Exception:  # noqa: BLE001 - 缓存失败不影响在线响应
                pass


def _read_replay_daily_cache(
    *,
    wm8: str,
    names_sig: str,
    db_sig: Optional[Tuple[str, int, int]],
    need_days: int,
) -> Optional[Dict[str, Any]]:
    if not wm8 or db_sig is None:
        return None
    key = (wm8, names_sig, db_sig)
    with _REPLAY_CACHE_LOCK:
        doc = _REPLAY_MEM_CACHE.get(key)
        if (
            isinstance(doc, dict)
            and doc.get("schema") == CACHE_SCHEMA_VERSION
            and int(doc.get("need_days") or 0) >= need_days
            and isinstance(doc.get("days"), list)
        ):
            _REPLAY_MEM_CACHE.move_to_end(key)
            return doc
    return None


def _write_replay_daily_cache(
    *,
    wm8: str,
    names_sig: str,
    db_sig: Optional[Tuple[str, int, int]],
    doc: Dict[str, Any],
) -> None:
    if not wm8 or db_sig is None:
        return
    key = (wm8, names_sig, db_sig)
    with _REPLAY_CACHE_LOCK:
        _REPLAY_MEM_CACHE[key] = doc
        _REPLAY_MEM_CACHE.move_to_end(key)
        while len(_REPLAY_MEM_CACHE) > _REPLAY_MEM_MAX:
            _REPLAY_MEM_CACHE.popitem(last=False)


def _compute_or_load_kline_history(
    conn,
    *,
    history_days: int,
    ctx: Any,
    tables: Set[str],
    names_map: Dict[str, str],
    names_sig: str,
    eligible_names: Dict[str, str],
    eligible_codes: List[str],
    in_replay: bool,
    wm8: str,
) -> Optional[Dict[str, Any]]:
    """计算（或命中缓存读取）基于 `kline` 的收盘历史每日指标包。"""
    req_days = int(history_days) if history_days and history_days > 0 else 60
    need_days = max(req_days + 60, 260)
    db_sig = _db_file_sig(conn)

    # 回放态：按 (watermark_d8, names_sig, db_sig) 复用当日不可变 T-1 静态计算结果（与实盘缓存完全隔离）
    if in_replay and wm8 and db_sig is not None:
        r_hit = _read_replay_daily_cache(
            wm8=wm8,
            names_sig=names_sig,
            db_sig=db_sig,
            need_days=need_days,
        )
        if r_hit is not None:
            return r_hit

    # 实盘态先用 <0.3ms 极速探针校验内存/磁盘缓存（命中直接跳过全量日历与 kline 查询）
    if not in_replay and db_sig is not None:
        fast_max = _probe_max_kline_date(conn, eligible_codes)
        if fast_max:
            hit = _read_daily_cache(
                ctx,
                max_kline_date=fast_max,
                names_sig=names_sig,
                db_sig=db_sig,
                need_days=need_days,
            )
            if hit is not None:
                return hit

    cal_dates, db_min_date, max_kline_date = _probe_kline_calendar(
        conn, eligible_codes, wm8=wm8 if in_replay else ""
    )
    if len(cal_dates) < 2 or not max_kline_date:
        return None

    if not in_replay and db_sig is not None:
        hit = _read_daily_cache(
            ctx,
            max_kline_date=max_kline_date,
            names_sig=names_sig,
            db_sig=db_sig,
            need_days=need_days,
        )
        if hit is not None:
            return hit

    # 留 1 个前置交易日建立首日昨收（len > need_days+1 时从末尾截出 need_days+1 个交易日）
    if len(cal_dates) > need_days + 1:
        start_date = cal_dates[-(need_days + 1)]
    else:
        start_date = cal_dates[0]

    bars_by_code = _load_kline_bars(
        conn,
        eligible_codes,
        start_date,
        wm8=wm8 if in_replay else "",
    )
    if not bars_by_code:
        return None

    stock_first_dates, prior_counts = _probe_ipo_first_dates(
        conn,
        bars_by_code,
        db_min_date=db_min_date,
        wm8=wm8 if in_replay else "",
    )
    corp_actions, factors, ex_div_source = _load_ex_dividend_data(
        conn,
        tables,
        eligible_codes,
        start_date,
        wm8=wm8 if in_replay else "",
    )

    days, last_zt_streaks, recent_ipo_counts = calc.compute_daily_metrics(
        bars_by_code,
        eligible_names=eligible_names if eligible_names else None,
        corp_actions=corp_actions,
        factors=factors,
        stock_first_dates=stock_first_dates,
        db_min_date=db_min_date,
        prior_bar_counts=prior_counts,
    )
    if not days:
        return None

    # 合并 sentiment 表已有 stage / stage_note（缺失时由轻规则兜底）
    sent_stages = _load_sentiment_stages(conn, tables, wm8=wm8 if in_replay else "")
    prev_day: Optional[Dict[str, Any]] = None
    for d in days:
        td = d["trade_date"]
        if td in sent_stages:
            d["stage"], d["stage_note"] = sent_stages[td]
        else:
            d["stage"], d["stage_note"] = calc.infer_stage(d, prev_day)
        prev_day = d

    doc: Dict[str, Any] = {
        "schema": CACHE_SCHEMA_VERSION,
        "max_kline_date": max_kline_date,
        "names_sig": names_sig,
        "db_file": db_sig[0] if db_sig else None,
        "db_mtime_ns": db_sig[1] if db_sig else None,
        "db_size": db_sig[2] if db_sig else None,
        "need_days": need_days,
        "ex_div_source": ex_div_source,
        "sentiment_present": bool(sent_stages),
        "eligible_count": len(eligible_codes),
        "days": days,
        "last_zt_streaks": last_zt_streaks,
        "recent_ipo_counts": recent_ipo_counts,
    }
    if in_replay:
        _write_replay_daily_cache(wm8=wm8, names_sig=names_sig, db_sig=db_sig, doc=doc)
    else:
        _write_daily_cache(ctx, doc, db_sig)
    return doc


# ---------------------------------------------------------------- 盘中实时叠加

def _extract_hm(raw: Any) -> Optional[str]:
    """从 `'YYYY-MM-DD HH:MM:SS'` / `'HH:MM:SS'` / `'HH:MM'` 提取合法 `'HH:MM'`。"""
    s = str(raw or "").strip()
    if not s:
        return None
    if len(s) >= 16 and s[10] in (" ", "T"):
        s = s[11:]
    if len(s) >= 5 and s[2] == ":" and s[:2].isdigit() and s[3:5].isdigit():
        hh, mm = int(s[:2]), int(s[3:5])
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    return None


def _resolve_live_hm(
    snap: Mapping[str, Any],
    quotes: Mapping[str, Mapping[str, Any]],
    now: Optional[_dt.datetime],
) -> str:
    hm = _extract_hm(snap.get("asof"))
    if hm:
        return hm
    if now is not None:
        return now.strftime("%H:%M")
    best_qt: Optional[str] = None
    for rec in quotes.values():
        if isinstance(rec, Mapping):
            cand = _extract_hm(rec.get("quote_time"))
            if cand and (best_qt is None or cand > best_qt):
                best_qt = cand
    if best_qt:
        return best_qt
    return _dt.datetime.now().strftime("%H:%M")


def _resolve_live_state(
    ctx: Any,
    *,
    latest_kline_date: str,
    last_zt_streaks: Mapping[str, int],
    recent_ipo_counts: Mapping[str, int],
    names_map: Mapping[str, str],
    in_replay: bool,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, Any]:
    """判定实时态并按 4A 规则现算盘中实时点或 09:25 竞价溢价（回放态恒返 CLOSE）。"""
    closed: Dict[str, Any] = {
        "live_phase": "CLOSE",
        "is_live": False,
        "live_time": None,
        "live_progress": None,
        "live_early": False,
        "live_row": None,
        "preopen_premium": None,
    }
    if in_replay or ctx is None:
        return closed

    should_live, _reason = live_overlay.should_overlay(ctx, latest_kline_date, now=now)
    # 实盘已固化/休市/盘前：真实未打桩 LiveQuoteHub 无需读盘全量 5580 股快照（省去 ~180ms）
    if not should_live:
        try:
            q_mod = getattr(ctx, "quotes", None)
        except Exception:  # noqa: BLE001
            q_mod = None
        snap_fn = getattr(q_mod, "live_snapshot", None) if q_mod is not None else None
        if (
            getattr(q_mod, "__name__", "") == "app.core.quotes"
            and getattr(snap_fn, "__module__", "") == "app.core.live_quotes"
        ):
            return closed

    snap = live_overlay.get_live_snapshot(
        ctx,
        include_etf=False,
        allow_fetch=should_live,
        wait_s=1.0 if should_live else 0.0,
        now=now,
    )
    quotes = snap.get("quotes") if isinstance(snap, Mapping) else None
    quote_date = calc.normalize_date8(snap.get("trade_date") if isinstance(snap, Mapping) else None)
    if not quote_date or not isinstance(quotes, Mapping) or not quotes:
        return closed
    if latest_kline_date and quote_date <= latest_kline_date:
        return closed

    hm = _resolve_live_hm(snap, quotes, now)
    is_frozen_close = bool(snap.get("frozen_close")) or str(snap.get("phase") or "") == "post_close"
    eligible_live = calc.filter_eligible_names(names_map, exclude_nc=True) if names_map else {}

    # 1. t >= 15:00（含收盘定格但尚未盘后入库）：POST_CLOSE_LIVE
    if is_frozen_close or hm >= "15:00":
        live_row = calc.compute_live_day(
            quote_date,
            quotes,
            last_zt_streaks,
            eligible_names_live=eligible_live if eligible_live else None,
            use_orderbook=False,
            recent_ipo_counts=recent_ipo_counts,
        )
        if live_row is None:
            return closed
        return {
            "live_phase": "POST_CLOSE_LIVE",
            "is_live": True,
            "live_time": "15:00",
            "live_progress": 1.0,
            "live_early": False,
            "live_row": live_row,
            "preopen_premium": None,
        }

    # 2. 09:30 <= t < 15:00：INTRADAY
    if hm >= "09:30":
        live_row = calc.compute_live_day(
            quote_date,
            quotes,
            last_zt_streaks,
            eligible_names_live=eligible_live if eligible_live else None,
            use_orderbook=True,
            recent_ipo_counts=recent_ipo_counts,
        )
        if live_row is None:
            return closed
        prog = engine.intraday_zt_progress(hm)
        return {
            "live_phase": "INTRADAY",
            "is_live": True,
            "live_time": hm,
            "live_progress": prog,
            "live_early": bool(hm < "09:45"),
            "live_row": live_row,
            "preopen_premium": None,
        }

    # 3. 09:25 <= t < 09:30：PREOPEN（保留 T-1 收盘 6 因子分，额外透出集合竞价开盘溢价）
    if hm >= "09:25":
        pre_prem = calc.compute_preopen_premium(
            quotes,
            last_zt_streaks.keys(),
            eligible_names_live=eligible_live if eligible_live else None,
        )
        return {
            "live_phase": "PREOPEN",
            "is_live": False,
            "live_time": hm,
            "live_progress": None,
            "live_early": False,
            "live_row": None,
            "preopen_premium": pre_prem,
        }

    # 4. 盘前 < 09:25：CLOSE
    return closed


# ---------------------------------------------------------------- 旧 sentiment 回退路径（保留既有修复）

_SENTIMENT_COLUMNS = (
    "trade_date", "zt_total", "zt_ever", "dt_total", "height", "lb2plus",
    "up_cnt", "down_cnt", "reseal_rate", "stage", "stage_note",
    "promotion_2b", "promotion_3b", "promotion_4b", "promotion_5b", "premium",
)


def load_sentiment(conn) -> List[Dict[str, Any]]:
    """收盘口径的 sentiment 行，按 trade_date 升序（旧库无 kline 时回退使用）。"""
    in_replay, wm8 = _sim_watermark()
    cols = ", ".join(_SENTIMENT_COLUMNS)
    if in_replay and wm8:
        sql = f"SELECT {cols} FROM sentiment WHERE ts='close' AND trade_date <= ? ORDER BY trade_date"
        return [dict(r) for r in conn.execute(sql, (wm8,))]
    sql = f"SELECT {cols} FROM sentiment WHERE ts='close' ORDER BY trade_date"
    return [dict(r) for r in conn.execute(sql)]


def _limitup_levels(payload: Any) -> Optional[Dict[int, set]]:
    """从 `hithink_*_limitup.json` 取 {连板数: {代码}}。结构不符返回 None。"""
    try:
        items = payload["data"]["data"]["item"]
    except (TypeError, KeyError):
        return None
    levels: Dict[int, set] = {}
    for row in items or []:
        code = row.get("thscode") or row.get("ticker")
        cnt = row.get("continue_day_cnt")
        if not code or not isinstance(cnt, (int, float)):
            continue
        levels.setdefault(int(cnt), set()).add(code)
    return levels


def _ladder_levels(payload: Any) -> Optional[Dict[int, set]]:
    """从 `hithink_*_ladder.json` 取当日 {连板数: {代码}}。"""
    try:
        inner = payload["data"]["data"]
        date_list = inner["window"]["date_list"]
        items = inner["item"]
    except (TypeError, KeyError):
        return None
    today = date_list[0] if date_list else None
    levels: Dict[int, set] = {}
    for row in items or []:
        if today and row.get("date") != today:
            continue
        for board in (row.get("boards") or {}).values():
            if not isinstance(board, list):
                continue
            for stock in board:
                code = stock.get("thscode") or stock.get("ticker")
                num = stock.get("board_num")
                if not code or not isinstance(num, (int, float)):
                    continue
                levels.setdefault(int(num), set()).add(code)
    return levels


def load_pool() -> Tuple[Dict[str, Dict[int, set]], Dict[str, str]]:
    """加载旧涨停池（仅无 kline 表的兼容回退与历史测试使用；回放态隔离缓存并截断 <= wm8）。"""
    in_replay, wm8 = _sim_watermark()
    base = cache_dir()
    if in_replay:
        if not wm8:
            return {}, {}
        pool_r: Dict[str, Dict[int, set]] = {}
        source_r: Dict[str, str] = {}
        if base.is_dir():
            for name in sorted(os.listdir(base)):
                m = LIMITUP_RE.search(name)
                if not m or m.group(1) > wm8:
                    continue
                levels = _limitup_levels(_read_json(base / name))
                if levels:
                    pool_r[m.group(1)] = levels
                    source_r[m.group(1)] = "limitup"
            for name in sorted(os.listdir(base)):
                m = LADDER_RE.search(name)
                if not m or m.group(1) > wm8 or m.group(1) in pool_r:
                    continue
                levels = _ladder_levels(_read_json(base / name))
                if levels:
                    pool_r[m.group(1)] = levels
                    source_r[m.group(1)] = "ladder"
        return pool_r, source_r

    sig = _dir_signature(base, LIMITUP_RE) + _dir_signature(base, LADDER_RE)
    cached = _FILE_CACHE.get("pool")
    if cached and cached[0] == sig and (time.time() - cached[1]) < CACHE_TTL_S:
        return cached[2]

    pool: Dict[str, Dict[int, set]] = {}
    source: Dict[str, str] = {}
    if base.is_dir():
        for name in sorted(os.listdir(base)):
            m = LIMITUP_RE.search(name)
            if not m:
                continue
            levels = _limitup_levels(_read_json(base / name))
            if levels:
                pool[m.group(1)] = levels
                source[m.group(1)] = "limitup"
        for name in sorted(os.listdir(base)):
            m = LADDER_RE.search(name)
            if not m or m.group(1) in pool:
                continue
            levels = _ladder_levels(_read_json(base / name))
            if levels:
                pool[m.group(1)] = levels
                source[m.group(1)] = "ladder"
    _FILE_CACHE["pool"] = (sig, time.time(), (pool, source))
    return pool, source


def derive_promotions(
    pool: Dict[str, Dict[int, set]],
    trade_dates: Optional[List[str]] = None,
) -> Dict[str, Dict[str, Any]]:
    """逐日推算 2~5 板晋级率。分母 0、首日无「昨日」或跨缺口非相邻交易日 → 跳过/None。"""
    dates = sorted(pool)
    prev_td_of: Optional[Dict[str, str]] = None
    if trade_dates:
        td_sorted = sorted({str(d) for d in trade_dates if d})
        prev_td_of = {td_sorted[i]: td_sorted[i - 1] for i in range(1, len(td_sorted))}
    out: Dict[str, Dict[str, Any]] = {}
    for i, date in enumerate(dates):
        if i == 0:
            continue
        prev = dates[i - 1]
        if prev_td_of is not None and date in prev_td_of and prev != prev_td_of[date]:
            continue  # 中间缺了涨停池文件，拒绝跨日硬拼伪晋级率
        row: Dict[str, Any] = {}
        for n in PROMOTION_LEVELS:
            base_set = pool[prev].get(n) or set()
            up_set = pool[date].get(n + 1) or set()
            hit = base_set & up_set
            row["promotion_%db" % n] = (len(hit) / len(base_set)) if base_set else None
            row["base_%db" % n] = len(base_set)
            row["hit_%db" % n] = len(hit)
        row["prev_date"] = prev
        out[date] = row
    return out


def load_promotions(conn) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """旧 sentiment 回退路径的晋级率加载（保留库内原值不跨源混拼分母的修复）。"""
    pool, pool_source = load_pool()

    in_replay, wm8 = _sim_watermark()
    if in_replay and wm8:
        db_rows = [dict(r) for r in conn.execute(
            "SELECT trade_date, promotion_2b FROM sentiment WHERE ts='close' AND trade_date <= ? ORDER BY trade_date",
            (wm8,),
        )]
    else:
        db_rows = [dict(r) for r in conn.execute(
            "SELECT trade_date, promotion_2b FROM sentiment WHERE ts='close' ORDER BY trade_date"
        )]
    trade_dates = [str(r["trade_date"]) for r in db_rows if r.get("trade_date")]
    derived = derive_promotions(pool, trade_dates=trade_dates)
    db_rates = {str(r["trade_date"]): r["promotion_2b"] for r in db_rows if r["promotion_2b"] is not None}

    samples: Dict[str, Dict[str, Any]] = {}
    for date, row in derived.items():
        rate = row.get("promotion_2b")
        if rate is None:
            continue
        samples[date] = {
            "rate": float(rate),
            "base": row.get("base_2b"),
            "source": pool_source.get(date, "limitup"),
        }
    for date, pct in db_rates.items():
        try:
            rate = float(pct) / 100.0
        except (TypeError, ValueError):
            continue
        # 库内原值不跨源硬拼本地涨停池分母，避免口径混拼
        samples[date] = {"rate": rate, "base": None, "source": "db"}

    available = sorted(samples)
    origin = {d: samples[d]["source"] for d in available}
    meta = {
        "factor_available": bool(available),
        "n_dates": len(available),
        "first_date": available[0] if available else None,
        "last_date": available[-1] if available else None,
        "origin": origin,
        "min_sample": MIN_PROMOTION_SAMPLE,
        "base_threshold": engine.PROMOTION_BASE,
        "label": engine.PROMOTION_LABEL,
        "pool_dates": len(pool),
        "pool_first": min(pool) if pool else None,
        "pool_last": max(pool) if pool else None,
        "premium_available": False,
        "premium_reason": "旧 sentiment 回退模式（库内无 kline 表），无法现算昨日涨停股今日涨幅",
        "caliber": "回退口径：sentiment + xiaoshi_cache 涨停池；分母 < %d 只不给分" % MIN_PROMOTION_SAMPLE,
    }
    return samples, meta


# ---------------------------------------------------------------- 交叉校验

def sector_ladder_totals() -> Dict[str, float]:
    """{YYYYMMDD: limitup_total}（`sector_ladder_*.json`），供与 zt_total 逐日比对。"""
    in_replay, wm8 = _sim_watermark()
    base = panel_dir()
    if in_replay:
        if not wm8:
            return {}
        sig_r = _dir_signature(base, SECTOR_LADDER_RE)
        r_key = ("ladder_totals", str(base), wm8, sig_r)
        with _REPLAY_CACHE_LOCK:
            hit_r = _REPLAY_FILE_CACHE.get(r_key)
            if hit_r is not None:
                _REPLAY_FILE_CACHE.move_to_end(r_key)
                return dict(hit_r)
        out_r: Dict[str, float] = {}
        if base.is_dir():
            for name in os.listdir(base):
                m = SECTOR_LADDER_RE.search(name)
                if not m or m.group(1) > wm8:
                    continue
                payload = _read_json(base / name)
                if isinstance(payload, dict) and payload.get("limitup_total") is not None:
                    try:
                        out_r[m.group(1)] = float(payload["limitup_total"])
                    except (TypeError, ValueError):
                        continue
        with _REPLAY_CACHE_LOCK:
            _REPLAY_FILE_CACHE[r_key] = dict(out_r)
            _REPLAY_FILE_CACHE.move_to_end(r_key)
            while len(_REPLAY_FILE_CACHE) > _REPLAY_MEM_MAX:
                _REPLAY_FILE_CACHE.popitem(last=False)
        return out_r

    cached = _FILE_CACHE.get("ladder_totals")
    now_ts = time.time()
    if cached and cached[3] == base and (now_ts - cached[1]) < CACHE_TTL_S:
        return cached[2]

    sig = _dir_signature(base, SECTOR_LADDER_RE)
    if cached and cached[3] == base and cached[0] == sig:
        _FILE_CACHE["ladder_totals"] = (sig, now_ts, cached[2], base)
        return cached[2]

    out: Dict[str, float] = {}
    if base.is_dir():
        for name in os.listdir(base):
            m = SECTOR_LADDER_RE.search(name)
            if not m:
                continue
            payload = _read_json(base / name)
            if isinstance(payload, dict) and payload.get("limitup_total") is not None:
                try:
                    out[m.group(1)] = float(payload["limitup_total"])
                except (TypeError, ValueError):
                    continue
    _FILE_CACHE["ladder_totals"] = (sig, now_ts, out, base)
    return out


# ---------------------------------------------------------------- 组装

def _attach_cross_checks(series: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    totals = sector_ladder_totals()
    diffs = []
    for point in series:
        ref = totals.get(point["date"])
        if ref is None or point.get("zt_total") is None:
            continue
        if abs(ref - float(point["zt_total"])) > 0.5:
            diffs.append({
                "date": point["date"],
                "sector_ladder": ref,
                "sentiment": point["zt_total"],
            })
    return {
        "sector_ladder_files": len(totals),
        "zt_total_mismatch": diffs[:10],
        "zt_total_mismatch_n": len(diffs),
    }


def _build_legacy_sentiment_payload(conn, history_days: int) -> Dict[str, Any]:
    """无 kline 表/数据时的兼容回退：沿用 sentiment + 涨停池，但输出完整 v2.0 契约字段。"""
    rows = load_sentiment(conn)
    promotions, promo_meta = load_promotions(conn)
    series = engine.score_series(rows, promotions)

    by_date = {r["trade_date"]: r for r in rows}
    for point in series:
        row = by_date.get(point["date"]) or {}
        point["stage"] = row.get("stage")
        point["stage_note"] = row.get("stage_note")
        point["zt_total"] = row.get("zt_total")
        point["zt_ever"] = row.get("zt_ever")
        point["dt_total"] = row.get("dt_total")
        point["height"] = row.get("height")
        point["lb2plus"] = row.get("lb2plus")
        point["up_cnt"] = row.get("up_cnt")
        point["down_cnt"] = row.get("down_cnt")
        point["reseal_rate"] = row.get("reseal_rate")
        sample = promotions.get(point["date"]) or {}
        point["promotion_2b"] = sample.get("rate")
        point["promotion_base"] = sample.get("base")
        point["promotion_source"] = sample.get("source")
        point["promotion_label"] = engine.PROMOTION_LABEL
        point["promotions_detail"] = None
        point["premium"] = None
        point["is_live"] = False
        point["live_phase"] = "CLOSE"
        point["live_time"] = None
        point["live_progress"] = None
        point["live_early"] = False
        point["preopen_premium"] = None

    today = series[-1] if series else None
    window = series[-history_days:] if history_days and history_days > 0 else series
    return {
        "ok": True,
        "asof": today["date"] if today else None,
        "is_live": False,
        "live_phase": "CLOSE",
        "live_time": None,
        "live_progress": None,
        "live_early": False,
        "premium": None,
        "preopen_premium": None,
        "today": today,
        "history": window,
        "history_full_n": len(series),
        "n_trade_dates": len(rows),
        "window": engine.WINDOW,
        "base_score": engine.BASE_SCORE,
        "bands": [{"lower": lo, "label": label} for lo, label in engine.BANDS],
        "burst_sign": engine.BURST_SIGN,
        "min_promotion_sample": engine.MIN_PROMOTION_SAMPLE,
        "caliber_version": engine.CALIBER_VERSION,
        "caliber_revised": engine.CALIBER_REVISED,
        "caliber_revision_note": engine.CALIBER_REVISION_NOTE,
        "promotion": {k: v for k, v in promo_meta.items() if k != "origin"},
        "checks": _attach_cross_checks(series),
        "caliber": {
            "version": engine.CALIBER_VERSION,
            "revised": engine.CALIBER_REVISED,
            "revision_note": engine.CALIBER_REVISION_NOTE,
            "source": "track_pool.db::sentiment (ts=close) + xiaoshi_cache 涨停池（无 kline 回退）",
            "stage": "stage/stage_note 是规则硬判，与打分并列展示、不合并",
            "window_includes_today": True,
            "burst_formula": "clamp(20 − 炸板率×100, ±20)",
            "promotion_formula": "clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < %d 只不给分" % engine.MIN_PROMOTION_SAMPLE,
        },
    }


def _enrich_kline_point(
    point: Dict[str, Any],
    day_row: Dict[str, Any],
    *,
    promo_source: str,
    is_live: bool,
    live_phase: str,
    live_time: Optional[str],
    live_progress: Optional[float],
    live_early: bool,
    preopen_premium: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    promo_detail = day_row.get("promotions_detail")
    all_zt = (promo_detail or {}).get("all_zt") or {}
    point["stage"] = day_row.get("stage")
    point["stage_note"] = day_row.get("stage_note")
    point["zt_total"] = day_row.get("zt_total")
    point["zt_ever"] = day_row.get("zt_ever")
    point["dt_total"] = day_row.get("dt_total")
    point["height"] = day_row.get("height")
    point["lb2plus"] = day_row.get("lb2plus")
    point["up_cnt"] = day_row.get("up_cnt")
    point["down_cnt"] = day_row.get("down_cnt")
    point["reseal_rate"] = day_row.get("reseal_rate")
    # 兼容旧消费端（如 thermometer /dims）：promotion_2b 填主因子 3C all_zt.rate
    point["promotion_2b"] = all_zt.get("rate")
    point["promotion_base"] = all_zt.get("base")
    point["promotion_source"] = promo_source
    point["promotion_label"] = engine.PROMOTION_LABEL
    point["promotions_detail"] = promo_detail
    point["premium"] = day_row.get("premium")
    point["is_live"] = bool(is_live)
    point["live_phase"] = live_phase
    point["live_time"] = live_time
    point["live_progress"] = live_progress
    point["live_early"] = bool(live_early)
    point["preopen_premium"] = preopen_premium
    return point


def build_payload(
    conn,
    history_days: int = 60,
    ctx: Any = None,
    *,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, Any]:
    """面板要的全部数据：今日明细（支持盘中实时）+ 近 N 日序列 + 口径元信息。

    `tools/emotion/build_emotion_evidence.py` 与 `backend.py` 共用本函数；`ctx=None` 兼容离线 CLI。
    """
    tables = _existing_tables(conn)
    in_replay, wm8 = _sim_watermark()

    if "kline" in tables:
        names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
        hist_pkg = _compute_or_load_kline_history(
            conn,
            history_days=history_days,
            ctx=ctx,
            tables=tables,
            names_map=names_map,
            names_sig=names_sig,
            eligible_names=eligible_names,
            eligible_codes=eligible_codes,
            in_replay=in_replay,
            wm8=wm8,
        )
        if hist_pkg and hist_pkg.get("days"):
            days: List[Dict[str, Any]] = hist_pkg["days"]
            promotions: Dict[str, Dict[str, Any]] = {}
            for d in days:
                all_zt = (d.get("promotions_detail") or {}).get("all_zt") or {}
                if all_zt.get("rate") is not None:
                    promotions[d["trade_date"]] = {
                        "rate": all_zt["rate"],
                        "base": all_zt.get("base"),
                        "source": "kline_calc",
                    }

            series = engine.score_series(days, promotions)
            for point, day_row in zip(series, days):
                _enrich_kline_point(
                    point,
                    day_row,
                    promo_source="kline_calc",
                    is_live=False,
                    live_phase="CLOSE",
                    live_time=None,
                    live_progress=None,
                    live_early=False,
                    preopen_premium=None,
                )

            latest_kline_date = str(hist_pkg.get("max_kline_date") or (days[-1]["trade_date"] if days else ""))
            live = _resolve_live_state(
                ctx,
                latest_kline_date=latest_kline_date,
                last_zt_streaks=hist_pkg.get("last_zt_streaks") or {},
                recent_ipo_counts=hist_pkg.get("recent_ipo_counts") or {},
                names_map=names_map,
                in_replay=in_replay,
                now=now,
            )

            if live["is_live"] and live.get("live_row") is not None:
                live_row = dict(live["live_row"])
                live_row["stage"], live_row["stage_note"] = calc.infer_stage(
                    live_row, days[-1] if days else None
                )
                all_zt_live = (live_row.get("promotions_detail") or {}).get("all_zt") or {}
                live_pt = engine.score_live_point(
                    live_row,
                    days,
                    promotion_rate=all_zt_live.get("rate"),
                    promotion_base=all_zt_live.get("base"),
                    live_progress=live["live_progress"],
                )
                _enrich_kline_point(
                    live_pt,
                    live_row,
                    promo_source="live_quotes",
                    is_live=True,
                    live_phase=live["live_phase"],
                    live_time=live["live_time"],
                    live_progress=live["live_progress"],
                    live_early=live["live_early"],
                    preopen_premium=None,
                )
                series.append(live_pt)
            elif live["live_phase"] == "PREOPEN" and series:
                # 09:25–09:30 竞价观察：today 保留 T-1 收盘 6 因子分，额外透出 preopen_premium
                series[-1]["live_phase"] = "PREOPEN"
                series[-1]["live_time"] = live["live_time"]
                series[-1]["preopen_premium"] = live["preopen_premium"]

            today = series[-1] if series else None
            window = series[-history_days:] if history_days and history_days > 0 else series

            promo_dates = [p["date"] for p in series if p.get("promotion_2b") is not None]
            has_premium = any(p.get("premium") is not None for p in series)
            ex_src = hist_pkg.get("ex_div_source") or "none"
            universe_note = (
                "仅沪深非 ST A 股（60/68.SH、00/30.SZ，剔北交所/ST/退/上市前5日新股；盘中叠加剔 N/C）"
                if names_map
                else "仅沪深 A 股（60/68.SH、00/30.SZ，未提供 stock_names.json 时跳过 ST 名称过滤）"
            )
            promo_meta = {
                "factor_available": bool(promo_dates),
                "n_dates": len(promo_dates),
                "first_date": promo_dates[0] if promo_dates else None,
                "last_date": promo_dates[-1] if promo_dates else None,
                "min_sample": engine.MIN_PROMOTION_SAMPLE,
                "base_threshold": engine.PROMOTION_BASE,
                "label": engine.PROMOTION_LABEL,
                "pool_dates": len(series),
                "pool_first": series[0]["date"] if series else None,
                "pool_last": series[-1]["date"] if series else None,
                "premium_available": has_premium,
                "premium_reason": (
                    "基于沪深非 ST 日线与除权昨收现算昨日全涨停股今日涨幅（含 09:25 竞价溢价），暂不入 6 因子总分"
                    if has_premium
                    else "当前样本不足 2 个相邻交易日，暂无法计算昨日涨停溢价"
                ),
                "caliber": (
                    f"3C 涨停连板率 = |昨日全涨停 ∩ 今日涨停| / |昨日全涨停|（中性基准 20%，"
                    f"分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分）；副栏并列展示 1进2 与 ≥2板综合"
                ),
            }
            return {
                "ok": True,
                "asof": today["date"] if today else None,
                "is_live": bool(live["is_live"]),
                "live_phase": live["live_phase"],
                "live_time": live["live_time"],
                "live_progress": live["live_progress"],
                "live_early": bool(live["live_early"]),
                "premium": today.get("premium") if today else None,
                "preopen_premium": live["preopen_premium"],
                "today": today,
                "history": window,
                "history_full_n": len(series),
                "n_trade_dates": len(series),
                "window": engine.WINDOW,
                "base_score": engine.BASE_SCORE,
                "bands": [{"lower": lo, "label": label} for lo, label in engine.BANDS],
                "burst_sign": engine.BURST_SIGN,
                "min_promotion_sample": engine.MIN_PROMOTION_SAMPLE,
                "caliber_version": engine.CALIBER_VERSION,
                "caliber_revised": engine.CALIBER_REVISED,
                "caliber_revision_note": engine.CALIBER_REVISION_NOTE,
                "promotion": promo_meta,
                "checks": _attach_cross_checks(series),
                "caliber": {
                    "version": engine.CALIBER_VERSION,
                    "revised": engine.CALIBER_REVISED,
                    "revision_note": engine.CALIBER_REVISION_NOTE,
                    "source": (
                        f"track_pool.db::kline 现算（除权源={ex_src}）+ stock_names.json"
                        + (" + LiveQuoteHub 盘中实时" if live["is_live"] else "")
                    ),
                    "universe": universe_note,
                    "ex_dividend_source": ex_src,
                    "st_lookahead_note": "历史回溯按当日 stock_names.json 剔除 ST/退，67 日实测摘戴帽前视偏差约 0.27%",
                    "stage": "sentiment.stage 优先，缺失时由现算轻规则兜底；与连续分并列展示、不合并",
                    "window_includes_today": True,
                    "live_window_isolated": True,
                    "burst_formula": "clamp(20 − 炸板率×100, ±20)；盘中曾涨停 <10 只暂不给分",
                    "promotion_formula": (
                        f"clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分"
                    ),
                },
            }

    if "sentiment" in tables:
        return _build_legacy_sentiment_payload(conn, history_days)

    return {
        "ok": True,
        "asof": None,
        "is_live": False,
        "live_phase": "CLOSE",
        "live_time": None,
        "live_progress": None,
        "live_early": False,
        "premium": None,
        "preopen_premium": None,
        "today": None,
        "history": [],
        "history_full_n": 0,
        "n_trade_dates": 0,
        "window": engine.WINDOW,
        "base_score": engine.BASE_SCORE,
        "bands": [{"lower": lo, "label": label} for lo, label in engine.BANDS],
        "burst_sign": engine.BURST_SIGN,
        "min_promotion_sample": engine.MIN_PROMOTION_SAMPLE,
        "caliber_version": engine.CALIBER_VERSION,
        "caliber_revised": engine.CALIBER_REVISED,
        "caliber_revision_note": engine.CALIBER_REVISION_NOTE,
        "promotion": {"factor_available": False, "n_dates": 0, "min_sample": engine.MIN_PROMOTION_SAMPLE},
        "checks": {"sector_ladder_files": 0, "zt_total_mismatch": [], "zt_total_mismatch_n": 0},
        "caliber": {
            "version": engine.CALIBER_VERSION,
            "revised": engine.CALIBER_REVISED,
            "revision_note": engine.CALIBER_REVISION_NOTE,
        },
    }


def load_daily_history(
    conn,
    *,
    min_days: int = 260,
    ctx: Any = None,
) -> Tuple[List[Dict[str, Any]], str]:
    """返回 emotion v2.0 沪深非 ST kline 现算收盘日序列（升序），供下游只读复核/分位计算。

    无 kline 表或无有效日线时返回 `([], "none")`，由调用方决定是否回退旧 `sentiment` 表。
    回放态自动按 `daily_watermark` 截断且不读写任何实时缓存。
    """
    tables = _existing_tables(conn)
    if "kline" not in tables:
        return [], "none"
    in_replay, wm8 = _sim_watermark()
    names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn,
        history_days=max(int(min_days) - 60, 200),
        ctx=ctx,
        tables=tables,
        names_map=names_map,
        names_sig=names_sig,
        eligible_names=eligible_names,
        eligible_codes=eligible_codes,
        in_replay=in_replay,
        wm8=wm8,
    )
    days = (hist_pkg or {}).get("days") or []
    if not days:
        return [], "none"
    out: List[Dict[str, Any]] = []
    for d in days:
        all_zt = (d.get("promotions_detail") or {}).get("all_zt") or {}
        promo_rate = all_zt.get("rate")
        out.append({
            "trade_date": str(d.get("trade_date") or ""),
            "up_cnt": d.get("up_cnt"),
            "down_cnt": d.get("down_cnt"),
            "zt_total": d.get("zt_total"),
            "dt_total": d.get("dt_total"),
            "zt_ever": d.get("zt_ever"),
            "height": d.get("height"),
            "lb2plus": d.get("lb2plus"),
            "promotion_2b": None if promo_rate is None else round(float(promo_rate) * 100.0, 4),
            "promotion_base": all_zt.get("base"),
        })
    return out, "emotion_v2"


def prewarm_replay(
    conn,
    *,
    wm8: str,
    history_days: int = 200,
    ctx: Any = None,
) -> Dict[str, Any]:
    """显式按回放水位线 `wm8` 预热回放态只读内存缓存（绝不读写实盘缓存，零未来泄露）。"""
    w8 = calc.normalize_date8(wm8)
    if not w8:
        return {"ok": False, "reason": "invalid_wm8"}
    tables = _existing_tables(conn)
    if "kline" not in tables:
        return {"ok": False, "reason": "no_kline_table"}
    names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn,
        history_days=max(int(history_days or 200), 200),
        ctx=ctx,
        tables=tables,
        names_map=names_map,
        names_sig=names_sig,
        eligible_names=eligible_names,
        eligible_codes=eligible_codes,
        in_replay=True,
        wm8=w8,
    )
    return {
        "ok": bool(hist_pkg and hist_pkg.get("days")),
        "wm8": w8,
        "days": len((hist_pkg or {}).get("days") or []),
    }


def clear_cache() -> None:
    """测试与离线脚本用：丢掉进程内文件缓存、现算内存缓存与回放态只读缓存。"""
    _FILE_CACHE.clear()
    _DAILY_MEM_CACHE.clear()
    _NAMES_MEM_CACHE.clear()
    with _REPLAY_CACHE_LOCK:
        _REPLAY_MEM_CACHE.clear()
        _REPLAY_FILE_CACHE.clear()
