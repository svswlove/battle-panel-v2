# -*- coding: utf-8 -*-
"""emotion 插件 · 取数层 v2.0（只读；沪深非 ST kline 现算 + 缓存 + 盘中叠加 + 旧库回退）。"""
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
    try:
        return __import__(f"{__package__}.{mod_name}", fromlist=[mod_name]) if __package__ else __import__(f"app.plugins.emotion.{mod_name}", fromlist=[mod_name])
    except ImportError:  # pragma: no cover
        try:
            return __import__(f"app.plugins.emotion.{mod_name}", fromlist=[mod_name])
        except ImportError:
            spec = _ilu.spec_from_file_location(alias, Path(__file__).resolve().parent / f"{mod_name}.py")
            if spec is None or spec.loader is None:
                raise ImportError(f"无法加载 emotion 插件的 {mod_name} 模块")
            mod = _ilu.module_from_spec(spec)
            sys.modules[spec.name] = mod
            spec.loader.exec_module(mod)
            return mod


engine = _load_sibling("engine", "_panel_v2_emotion_engine")
calc = _load_sibling("calc", "_panel_v2_emotion_calc")

CACHE_DIRNAME = "xiaoshi_cache"
LIMITUP_RE = re.compile(r"hithink_(\d{8})_limitup\.json$")
LADDER_RE = re.compile(r"hithink_(\d{8})_ladder\.json$")
SECTOR_LADDER_RE = re.compile(r"sector_ladder_(\d{8})\.json$")
PROMOTION_LEVELS = (2, 3, 4, 5)
MIN_PROMOTION_SAMPLE = engine.MIN_PROMOTION_SAMPLE
DISK_CACHE_NAME = "daily_stats_v2"
CACHE_SCHEMA_VERSION = 3
PK_BATCH_SIZE = 500
_ANCHOR_CODES: Tuple[str, ...] = ("000001.SH", "000001.SZ", "600519.SH", "600000.SH", "300750.SZ")

CACHE_TTL_S = 180.0
_FILE_CACHE: Dict[str, Any] = {}
_DAILY_MEM_CACHE: Dict[str, Any] = {}
_NAMES_MEM_CACHE: Dict[str, Any] = {}
_REPLAY_CACHE_LOCK = threading.RLock()
_REPLAY_MEM_MAX = 16
_REPLAY_MEM_CACHE: "OrderedDict[Tuple[Any, ...], Dict[str, Any]]" = OrderedDict()
_REPLAY_FILE_CACHE: "OrderedDict[Tuple[Any, ...], Any]" = OrderedDict()

_POINT_DAY_FIELDS = ("stage", "stage_note", "zt_total", "zt_ever", "dt_total", "height", "lb2plus", "up_cnt", "down_cnt", "reseal_rate")
_SENTIMENT_COLUMNS = (
    "trade_date", "zt_total", "zt_ever", "dt_total", "height", "lb2plus",
    "up_cnt", "down_cnt", "reseal_rate", "stage", "stage_note",
    "promotion_2b", "promotion_3b", "promotion_4b", "promotion_5b", "premium",
)


def cache_dir() -> Path:
    return Path(paths.SUMMER_TOOLS_DIR) / CACHE_DIRNAME


def panel_dir() -> Path:
    return Path(paths.DATA_DIR) / "panel"


def _dir_signature(base: Path, pattern: "re.Pattern[str]") -> Tuple[Any, ...]:
    if not base.is_dir():
        return (0, 0.0)
    count, newest = 0, 0.0
    for name in os.listdir(base):
        if pattern.search(name):
            count += 1
            try:
                newest = max(newest, (base / name).stat().st_mtime)
            except OSError:
                pass
    return (count, round(newest, 3))


def _sim_watermark() -> Tuple[bool, str]:
    if not is_replay():
        return False, ""
    wm = str(getattr(get_sim_context(), "daily_watermark", "") or "").replace("-", "")[:8]
    return True, (wm if len(wm) == 8 and wm.isdigit() else "")


def _read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lru_put(cache: "OrderedDict[Any, Any]", key: Any, val: Any) -> None:
    with _REPLAY_CACHE_LOCK:
        cache[key] = val
        cache.move_to_end(key)
        while len(cache) > _REPLAY_MEM_MAX:
            cache.popitem(last=False)


# ---------------------------------------------------------------- stock_names

def _load_stock_names_bundle(ctx: Any = None) -> Tuple[Dict[str, str], str, Dict[str, str], List[str]]:
    file_sig: Optional[Tuple[str, int, int]] = None
    sn_path = paths.json_path("stock_names")
    if sn_path is not None:
        try:
            p = Path(sn_path).resolve()
            if p.is_file():
                st = p.stat()
                file_sig = (str(p), int(st.st_mtime_ns), int(st.st_size))
        except OSError:
            pass

    jread_fn = getattr(ctx, "json_read", None) if ctx is not None else None
    unpatched = ctx is None or (type(ctx).__name__ == "PluginContext" and getattr(jread_fn, "__func__", None) is getattr(type(ctx), "json_read", None))
    use_cache = file_sig is not None and unpatched
    if use_cache:
        cached = _NAMES_MEM_CACHE.get("bundle")
        if cached is not None and cached[0] == file_sig:
            return cached[1]

    raw: Any = None
    if callable(jread_fn):
        try:
            raw = jread_fn("stock_names")
        except Exception:  # noqa: BLE001
            raw = None
    elif ctx is None and sn_path is not None and Path(sn_path).is_file():
        raw = _read_json(Path(sn_path))

    names_map = calc.parse_stock_names(raw)
    if not names_map:
        res: Tuple[Dict[str, str], str, Dict[str, str], List[str]] = ({}, "empty", {}, [])
    else:
        crc = zlib.crc32("|".join(f"{k}:{names_map[k]}" for k in sorted(names_map)).encode("utf-8")) & 0xFFFFFFFF
        eligible_names = calc.filter_eligible_names(names_map, exclude_nc=False)
        res = (names_map, f"{len(names_map)}:{crc:08x}", eligible_names, sorted(eligible_names.keys()))

    if use_cache:
        _NAMES_MEM_CACHE["bundle"] = (file_sig, res)
    return res


def _load_stock_names(ctx: Any = None) -> Tuple[Dict[str, str], str]:
    names_map, names_sig, _, _ = _load_stock_names_bundle(ctx)
    return names_map, names_sig


# ---------------------------------------------------------------- SQLite 探测 & 取数

def _existing_tables(conn) -> Set[str]:
    try:
        return {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall() if r and r[0]}
    except Exception:  # noqa: BLE001
        return set()


def _table_columns_info(conn, table_name: str) -> Dict[str, str]:
    try:
        return {str(r[1]): str(r[2] or "").upper() for r in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()}
    except Exception:  # noqa: BLE001
        return {}


def _db_file_sig(conn) -> Optional[Tuple[str, int, int]]:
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


def _wm_sql(base_sql: str, params: Sequence[Any], wm_val: Any = "", col: str = "trade_date", tail: str = "") -> Tuple[str, Tuple[Any, ...]]:
    if wm_val != "" and wm_val is not None:
        return f"{base_sql} AND {col} <= ?{tail}", (*params, wm_val)
    return f"{base_sql}{tail}", tuple(params)


def _probe_kline_calendar(conn, eligible_codes: Sequence[str], *, wm8: str = "") -> Tuple[List[str], Optional[str], Optional[str]]:
    candidates: List[str] = []
    seen: Set[str] = set()
    sample_limit = len(eligible_codes) if len(eligible_codes) <= 80 else 8
    for c in (*_ANCHOR_CODES, *eligible_codes[:sample_limit]):
        if c and c not in seen:
            seen.add(c)
            candidates.append(c)

    cal_set: Set[str] = set()
    hits, max_hits = 0, (80 if len(eligible_codes) <= 80 else 3)
    for code in candidates:
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date ASC")
        rows = conn.execute(sql, params).fetchall()
        if rows:
            cal_set.update(d8 for r in rows if (d8 := calc.normalize_date8(r[0])))
            hits += 1
            if hits >= max_hits:
                break

    if not cal_set:
        cur_code = ""
        for _ in range(6):
            row = conn.execute("SELECT ts_code FROM kline WHERE ts_code > ? ORDER BY ts_code ASC LIMIT 1", (cur_code,)).fetchone()
            if not row:
                break
            cur_code = str(row[0])
            sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (cur_code,), wm8, tail=" ORDER BY trade_date ASC")
            cal_set.update(d8 for r in conn.execute(sql, params).fetchall() if (d8 := calc.normalize_date8(r[0])))

    if not cal_set:
        return [], None, None
    dates = sorted(cal_set)
    return dates, dates[0], dates[-1]


def _probe_max_kline_date(conn, eligible_codes: Sequence[str], *, wm8: str = "") -> Optional[str]:
    candidates = list(_ANCHOR_CODES) + [c for c in eligible_codes[:4] if c not in _ANCHOR_CODES]
    best: Optional[str] = None
    hits = 0
    for code in candidates:
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date DESC LIMIT 1")
        row = conn.execute(sql, params).fetchone()
        if row and row[0]:
            d8 = calc.normalize_date8(row[0])
            if d8 and (best is None or d8 > best):
                best = d8
            hits += 1
            if hits >= 2:
                break
    return best


def _load_kline_bars(conn, eligible_codes: Sequence[str], start_date: str, *, wm8: str = "") -> Dict[str, List[Tuple[str, Any, Any, Any, Any]]]:
    bars: Dict[str, List[Tuple[str, Any, Any, Any, Any]]] = {}
    old_rf = getattr(conn, "row_factory", None)
    try:
        conn.row_factory = None
    except Exception:  # noqa: BLE001
        old_rf = None
    try:
        batches = [eligible_codes[i: i + PK_BATCH_SIZE] for i in range(0, len(eligible_codes), PK_BATCH_SIZE)] if eligible_codes else [None]
        for batch in batches:
            if batch is not None:
                ph = ",".join("?" * len(batch))
                sql, params = _wm_sql(f"SELECT ts_code, trade_date, open, high, close FROM kline WHERE ts_code IN ({ph}) AND trade_date >= ?", (*batch, start_date), wm8)
            else:
                sql, params = _wm_sql("SELECT ts_code, trade_date, open, high, close FROM kline WHERE trade_date >= ?", (start_date,), wm8)
            for ts_code, td, o, h, c in conn.execute(sql, params):
                code = ts_code if batch is not None else str(ts_code)
                if batch is None and not calc.is_hs_a_share(code):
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
    for lst in bars.values():
        if len(lst) > 1:
            lst.sort(key=lambda x: x[0])
    return bars


def _probe_ipo_first_dates(
    conn, bars_by_code: Mapping[str, Sequence[Tuple[str, Any, Any, Any, Any]]], *, db_min_date: Optional[str], wm8: str = "",
) -> Tuple[Dict[str, str], Dict[str, int]]:
    if not bars_by_code or not db_min_date:
        return {}, {}
    window_min = min(b[0][0] for b in bars_by_code.values() if b)
    suspects = list(bars_by_code.keys()) if len(bars_by_code) <= 100 else [c for c, b in bars_by_code.items() if b and b[0][0] > window_min]
    first_dates: Dict[str, str] = {}
    prior_counts: Dict[str, int] = {}
    for code in suspects:
        first_in_win = bars_by_code[code][0][0]
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date ASC LIMIT 5")
        early = [d8 for r in conn.execute(sql, params).fetchall() if (d8 := calc.normalize_date8(r[0]))]
        if early:
            first_dates[code] = early[0]
            prior_counts[code] = sum(1 for d in early if d < first_in_win)
    return first_dates, prior_counts


def _load_ex_dividend_data(
    conn, tables: Set[str], eligible_codes: Sequence[str], start_date: str, *, wm8: str = "",
) -> Tuple[Optional[Dict[str, List[Tuple[str, float, float]]]], Optional[Dict[str, Dict[str, Tuple[float, float]]]], str]:
    if "corp_action" in tables:
        cols = _table_columns_info(conn, "corp_action")
        dcol = "event_date" if "event_date" in cols else ("ex_date" if "ex_date" in cols else None)
        if dcol and {"ts_code", "m", "c"}.issubset(cols):
            is_int = "INT" in cols.get(dcol, "")
            s_p: Any = int(start_date) if is_int else str(start_date)
            e_p: Any = (int(wm8) if is_int else str(wm8)) if wm8 else ""
            sql, params = _wm_sql(f'SELECT ts_code, "{dcol}", m, c FROM corp_action WHERE "{dcol}" >= ?', (s_p,), e_p, col=f'"{dcol}"', tail=f' ORDER BY ts_code, "{dcol}"')
            ca_map: Dict[str, List[Tuple[str, float, float]]] = {}
            for ts_code, ed, m, c in conn.execute(sql, params).fetchall():
                code = str(ts_code)
                d8, mv, cv = calc.normalize_date8(ed), calc._as_float(m), calc._as_float(c)
                if calc.is_hs_a_share(code) and d8 and mv is not None and mv > 0.0 and cv is not None:
                    ca_map.setdefault(code, []).append((d8, mv, cv))
            return ca_map, None, "corp_action"

    if "factor" in tables:
        cols = _table_columns_info(conn, "factor")
        if {"ts_code", "trade_date", "qfq_scale", "qfq_offset"}.issubset(cols):
            fac_map: Dict[str, Dict[str, Tuple[float, float]]] = {}
            batches = [eligible_codes[i: i + PK_BATCH_SIZE] for i in range(0, len(eligible_codes), PK_BATCH_SIZE)] if eligible_codes else [None]
            for batch in batches:
                if batch is not None:
                    ph = ",".join("?" * len(batch))
                    sql, params = _wm_sql(f"SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor WHERE ts_code IN ({ph}) AND trade_date >= ?", (*batch, start_date), wm8)
                else:
                    sql, params = _wm_sql("SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor WHERE trade_date >= ?", (start_date,), wm8)
                for ts_code, td, sc, off in conn.execute(sql, params):
                    code = str(ts_code)
                    if batch is None and not calc.is_hs_a_share(code):
                        continue
                    d8, sv, ov = calc.normalize_date8(td), calc._as_float(sc), calc._as_float(off)
                    if d8 and sv is not None and sv > 0.0 and ov is not None:
                        fac_map.setdefault(code, {})[d8] = (sv, ov)
            return None, fac_map, "factor"

    return None, None, "none"


def _load_sentiment_stages(conn, tables: Set[str], *, wm8: str = "") -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    if "sentiment" not in tables:
        return {}
    cols = _table_columns_info(conn, "sentiment")
    if not {"trade_date", "ts", "stage"}.issubset(cols):
        return {}
    sel = "trade_date, stage, stage_note" if "stage_note" in cols else "trade_date, stage, NULL"
    try:
        sql, params = _wm_sql(f"SELECT {sel} FROM sentiment WHERE ts='close'", (), wm8, tail=" ORDER BY trade_date")
        rows = conn.execute(sql, params).fetchall()
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, Tuple[Optional[str], Optional[str]]] = {}
    for td, st, note in rows:
        d8 = calc.normalize_date8(td)
        if d8 and st:
            out[d8] = (str(st), None if note is None else str(note))
    return out


# ---------------------------------------------------------------- 缓存读写

def _cache_matches(doc: Any, *, max_kline_date: str, names_sig: str, db_sig: Tuple[str, int, int], need_days: int) -> bool:
    return (
        isinstance(doc, dict)
        and doc.get("schema") == CACHE_SCHEMA_VERSION
        and doc.get("max_kline_date") == max_kline_date
        and doc.get("names_sig") == names_sig
        and (doc.get("db_file"), doc.get("db_mtime_ns"), doc.get("db_size")) == db_sig
        and int(doc.get("need_days") or 0) >= need_days
        and isinstance(doc.get("days"), list)
    )


def _read_daily_cache(ctx: Any, *, max_kline_date: str, names_sig: str, db_sig: Optional[Tuple[str, int, int]], need_days: int) -> Optional[Dict[str, Any]]:
    if db_sig is None:
        return None
    kw = dict(max_kline_date=max_kline_date, names_sig=names_sig, db_sig=db_sig, need_days=need_days)
    mem = _DAILY_MEM_CACHE.get(DISK_CACHE_NAME)
    if _cache_matches(mem, **kw):
        return mem
    cread = getattr(ctx, "cache_read", None) if ctx is not None else None
    if callable(cread):
        try:
            disk = cread(DISK_CACHE_NAME)
        except Exception:  # noqa: BLE001
            disk = None
        if _cache_matches(disk, **kw):
            _DAILY_MEM_CACHE[DISK_CACHE_NAME] = disk
            return disk
    return None


def _write_daily_cache(ctx: Any, doc: Dict[str, Any], db_sig: Optional[Tuple[str, int, int]]) -> None:
    if db_sig is None:
        return
    _DAILY_MEM_CACHE[DISK_CACHE_NAME] = doc
    cwrite = getattr(ctx, "cache_write", None) if ctx is not None else None
    if callable(cwrite):
        try:
            cwrite(DISK_CACHE_NAME, doc)
        except Exception:  # noqa: BLE001
            pass


def _read_replay_daily_cache(*, wm8: str, names_sig: str, db_sig: Optional[Tuple[str, int, int]], need_days: int) -> Optional[Dict[str, Any]]:
    if not wm8 or db_sig is None:
        return None
    key = (wm8, names_sig, db_sig)
    with _REPLAY_CACHE_LOCK:
        doc = _REPLAY_MEM_CACHE.get(key)
        if isinstance(doc, dict) and doc.get("schema") == CACHE_SCHEMA_VERSION and int(doc.get("need_days") or 0) >= need_days and isinstance(doc.get("days"), list):
            _REPLAY_MEM_CACHE.move_to_end(key)
            return doc
    return None


def _write_replay_daily_cache(*, wm8: str, names_sig: str, db_sig: Optional[Tuple[str, int, int]], doc: Dict[str, Any]) -> None:
    if wm8 and db_sig is not None:
        _lru_put(_REPLAY_MEM_CACHE, (wm8, names_sig, db_sig), doc)


def _compute_or_load_kline_history(
    conn, *, history_days: int, ctx: Any, tables: Set[str], names_map: Dict[str, str], names_sig: str,
    eligible_names: Dict[str, str], eligible_codes: List[str], in_replay: bool, wm8: str,
) -> Optional[Dict[str, Any]]:
    req_days = int(history_days) if history_days and history_days > 0 else 60
    need_days = max(req_days + 60, 260)
    db_sig = _db_file_sig(conn)
    eff_wm = wm8 if in_replay else ""

    if in_replay and wm8 and db_sig is not None:
        r_hit = _read_replay_daily_cache(wm8=wm8, names_sig=names_sig, db_sig=db_sig, need_days=need_days)
        if r_hit is not None:
            return r_hit

    if not in_replay and db_sig is not None:
        fast_max = _probe_max_kline_date(conn, eligible_codes)
        if fast_max:
            hit = _read_daily_cache(ctx, max_kline_date=fast_max, names_sig=names_sig, db_sig=db_sig, need_days=need_days)
            if hit is not None:
                return hit

    cal_dates, db_min_date, max_kline_date = _probe_kline_calendar(conn, eligible_codes, wm8=eff_wm)
    if len(cal_dates) < 2 or not max_kline_date:
        return None
    if not in_replay and db_sig is not None:
        hit = _read_daily_cache(ctx, max_kline_date=max_kline_date, names_sig=names_sig, db_sig=db_sig, need_days=need_days)
        if hit is not None:
            return hit

    start_date = cal_dates[-(need_days + 1)] if len(cal_dates) > need_days + 1 else cal_dates[0]
    bars_by_code = _load_kline_bars(conn, eligible_codes, start_date, wm8=eff_wm)
    if not bars_by_code:
        return None

    stock_first_dates, prior_counts = _probe_ipo_first_dates(conn, bars_by_code, db_min_date=db_min_date, wm8=eff_wm)
    corp_actions, factors, ex_div_source = _load_ex_dividend_data(conn, tables, eligible_codes, start_date, wm8=eff_wm)
    days, last_zt_streaks, recent_ipo_counts = calc.compute_daily_metrics(
        bars_by_code, eligible_names=eligible_names or None, corp_actions=corp_actions, factors=factors,
        stock_first_dates=stock_first_dates, db_min_date=db_min_date, prior_bar_counts=prior_counts,
    )
    if not days:
        return None

    sent_stages = _load_sentiment_stages(conn, tables, wm8=eff_wm)
    prev_day: Optional[Dict[str, Any]] = None
    for d in days:
        td = d["trade_date"]
        d["stage"], d["stage_note"] = sent_stages[td] if td in sent_stages else calc.infer_stage(d, prev_day)
        prev_day = d

    doc: Dict[str, Any] = {
        "schema": CACHE_SCHEMA_VERSION, "max_kline_date": max_kline_date, "names_sig": names_sig,
        "db_file": db_sig[0] if db_sig else None, "db_mtime_ns": db_sig[1] if db_sig else None,
        "db_size": db_sig[2] if db_sig else None, "need_days": need_days, "ex_div_source": ex_div_source,
        "sentiment_present": bool(sent_stages), "eligible_count": len(eligible_codes),
        "days": days, "last_zt_streaks": last_zt_streaks, "recent_ipo_counts": recent_ipo_counts,
    }
    if in_replay:
        _write_replay_daily_cache(wm8=wm8, names_sig=names_sig, db_sig=db_sig, doc=doc)
    else:
        _write_daily_cache(ctx, doc, db_sig)
    return doc


# ---------------------------------------------------------------- 盘中实时叠加

def _extract_hm(raw: Any) -> Optional[str]:
    s = str(raw or "").strip()
    if len(s) >= 16 and s[10] in (" ", "T"):
        s = s[11:]
    if len(s) >= 5 and s[2] == ":" and s[:2].isdigit() and s[3:5].isdigit():
        hh, mm = int(s[:2]), int(s[3:5])
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    return None


def _resolve_live_hm(snap: Mapping[str, Any], quotes: Mapping[str, Mapping[str, Any]], now: Optional[_dt.datetime]) -> str:
    hm = _extract_hm(snap.get("asof"))
    if hm:
        return hm
    if now is not None:
        return now.strftime("%H:%M")
    qts = [c for rec in quotes.values() if isinstance(rec, Mapping) and (c := _extract_hm(rec.get("quote_time")))]
    return max(qts) if qts else _dt.datetime.now().strftime("%H:%M")


def _resolve_live_state(
    ctx: Any, *, latest_kline_date: str, last_zt_streaks: Mapping[str, int],
    recent_ipo_counts: Mapping[str, int], names_map: Mapping[str, str], in_replay: bool,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, Any]:
    closed: Dict[str, Any] = {
        "live_phase": "CLOSE", "is_live": False, "live_time": None,
        "live_progress": None, "live_early": False, "live_row": None, "preopen_premium": None,
    }
    if in_replay or ctx is None:
        return closed

    should_live, _ = live_overlay.should_overlay(ctx, latest_kline_date, now=now)
    if not should_live:
        try:
            q_mod = getattr(ctx, "quotes", None)
        except Exception:  # noqa: BLE001
            q_mod = None
        snap_fn = getattr(q_mod, "live_snapshot", None) if q_mod is not None else None
        if getattr(q_mod, "__name__", "") == "app.core.quotes" and getattr(snap_fn, "__module__", "") == "app.core.live_quotes":
            return closed

    snap = live_overlay.get_live_snapshot(ctx, include_etf=False, allow_fetch=should_live, wait_s=1.0 if should_live else 0.0, now=now)
    quotes = snap.get("quotes") if isinstance(snap, Mapping) else None
    quote_date = calc.normalize_date8(snap.get("trade_date") if isinstance(snap, Mapping) else None)
    if not quote_date or not isinstance(quotes, Mapping) or not quotes or (latest_kline_date and quote_date <= latest_kline_date):
        return closed

    hm = _resolve_live_hm(snap, quotes, now)
    is_frozen_close = bool(snap.get("frozen_close")) or str(snap.get("phase") or "") == "post_close"
    eligible_live = calc.filter_eligible_names(names_map, exclude_nc=True) if names_map else {}

    if is_frozen_close or hm >= "15:00":
        live_row = calc.compute_live_day(quote_date, quotes, last_zt_streaks, eligible_names_live=eligible_live or None, use_orderbook=False, recent_ipo_counts=recent_ipo_counts)
        return closed if live_row is None else {**closed, "live_phase": "POST_CLOSE_LIVE", "is_live": True, "live_time": "15:00", "live_progress": 1.0, "live_row": live_row}
    if hm >= "09:30":
        live_row = calc.compute_live_day(quote_date, quotes, last_zt_streaks, eligible_names_live=eligible_live or None, use_orderbook=True, recent_ipo_counts=recent_ipo_counts)
        if live_row is None:
            return closed
        return {**closed, "live_phase": "INTRADAY", "is_live": True, "live_time": hm, "live_progress": engine.intraday_zt_progress(hm), "live_early": hm < "09:45", "live_row": live_row}
    if hm >= "09:25":
        pre = calc.compute_preopen_premium(quotes, last_zt_streaks.keys(), eligible_names_live=eligible_live or None)
        return {**closed, "live_phase": "PREOPEN", "live_time": hm, "preopen_premium": pre}
    return closed


# ---------------------------------------------------------------- 旧 sentiment 回退路径

def load_sentiment(conn) -> List[Dict[str, Any]]:
    in_replay, wm8 = _sim_watermark()
    sql, params = _wm_sql(f"SELECT {', '.join(_SENTIMENT_COLUMNS)} FROM sentiment WHERE ts='close'", (), wm8 if in_replay else "", tail=" ORDER BY trade_date")
    return [dict(r) for r in conn.execute(sql, params)]


def _limitup_levels(payload: Any) -> Optional[Dict[int, set]]:
    try:
        items = payload["data"]["data"]["item"]
    except (TypeError, KeyError):
        return None
    levels: Dict[int, set] = {}
    for row in items or []:
        code, cnt = row.get("thscode") or row.get("ticker"), row.get("continue_day_cnt")
        if code and isinstance(cnt, (int, float)):
            levels.setdefault(int(cnt), set()).add(code)
    return levels


def _ladder_levels(payload: Any) -> Optional[Dict[int, set]]:
    try:
        inner = payload["data"]["data"]
        date_list, items = inner["window"]["date_list"], inner["item"]
    except (TypeError, KeyError):
        return None
    today = date_list[0] if date_list else None
    levels: Dict[int, set] = {}
    for row in items or []:
        if today and row.get("date") != today:
            continue
        for board in (row.get("boards") or {}).values():
            if isinstance(board, list):
                for stock in board:
                    code, num = stock.get("thscode") or stock.get("ticker"), stock.get("board_num")
                    if code and isinstance(num, (int, float)):
                        levels.setdefault(int(num), set()).add(code)
    return levels


def _scan_pool(base: Path, wm8: str = "") -> Tuple[Dict[str, Dict[int, set]], Dict[str, str]]:
    pool: Dict[str, Dict[int, set]] = {}
    src: Dict[str, str] = {}
    if not base.is_dir():
        return pool, src
    names = sorted(os.listdir(base))
    for rx, parser, tag in ((LIMITUP_RE, _limitup_levels, "limitup"), (LADDER_RE, _ladder_levels, "ladder")):
        for name in names:
            m = rx.search(name)
            if not m or (wm8 and m.group(1) > wm8) or (tag == "ladder" and m.group(1) in pool):
                continue
            levels = parser(_read_json(base / name))
            if levels:
                pool[m.group(1)], src[m.group(1)] = levels, tag
    return pool, src


def load_pool() -> Tuple[Dict[str, Dict[int, set]], Dict[str, str]]:
    in_replay, wm8 = _sim_watermark()
    base = cache_dir()
    if in_replay:
        return _scan_pool(base, wm8) if wm8 else ({}, {})
    sig = _dir_signature(base, LIMITUP_RE) + _dir_signature(base, LADDER_RE)
    cached = _FILE_CACHE.get("pool")
    if cached and cached[0] == sig and (time.time() - cached[1]) < CACHE_TTL_S:
        return cached[2]
    res = _scan_pool(base)
    _FILE_CACHE["pool"] = (sig, time.time(), res)
    return res


def derive_promotions(pool: Dict[str, Dict[int, set]], trade_dates: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    dates = sorted(pool)
    prev_td_of = None
    if trade_dates:
        td_s = sorted({str(d) for d in trade_dates if d})
        prev_td_of = {td_s[i]: td_s[i - 1] for i in range(1, len(td_s))}
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(1, len(dates)):
        date, prev = dates[i], dates[i - 1]
        if prev_td_of is not None and date in prev_td_of and prev != prev_td_of[date]:
            continue
        row: Dict[str, Any] = {"prev_date": prev}
        for n in PROMOTION_LEVELS:
            base_set, up_set = pool[prev].get(n) or set(), pool[date].get(n + 1) or set()
            hit = base_set & up_set
            row[f"promotion_{n}b"] = (len(hit) / len(base_set)) if base_set else None
            row[f"base_{n}b"], row[f"hit_{n}b"] = len(base_set), len(hit)
        out[date] = row
    return out


def load_promotions(conn) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    pool, pool_source = load_pool()
    in_replay, wm8 = _sim_watermark()
    sql, params = _wm_sql("SELECT trade_date, promotion_2b FROM sentiment WHERE ts='close'", (), wm8 if in_replay else "", tail=" ORDER BY trade_date")
    db_rows = [dict(r) for r in conn.execute(sql, params)]
    derived = derive_promotions(pool, trade_dates=[str(r["trade_date"]) for r in db_rows if r.get("trade_date")])

    samples: Dict[str, Dict[str, Any]] = {
        date: {"rate": float(row["promotion_2b"]), "base": row.get("base_2b"), "source": pool_source.get(date, "limitup")}
        for date, row in derived.items() if row.get("promotion_2b") is not None
    }
    for r in db_rows:
        if r["promotion_2b"] is not None:
            try:
                samples[str(r["trade_date"])] = {"rate": float(r["promotion_2b"]) / 100.0, "base": None, "source": "db"}
            except (TypeError, ValueError):
                pass

    available = sorted(samples)
    meta = {
        "factor_available": bool(available), "n_dates": len(available),
        "first_date": available[0] if available else None, "last_date": available[-1] if available else None,
        "origin": {d: samples[d]["source"] for d in available},
        "min_sample": MIN_PROMOTION_SAMPLE, "base_threshold": engine.PROMOTION_BASE, "label": engine.PROMOTION_LABEL,
        "pool_dates": len(pool), "pool_first": min(pool) if pool else None, "pool_last": max(pool) if pool else None,
        "premium_available": False,
        "premium_reason": "旧 sentiment 回退模式（库内无 kline 表），无法现算昨日涨停股今日涨幅",
        "caliber": f"回退口径：sentiment + xiaoshi_cache 涨停池；分母 < {MIN_PROMOTION_SAMPLE} 只不给分",
    }
    return samples, meta


# ---------------------------------------------------------------- 交叉校验 & 组装

def _scan_ladder_totals(base: Path, wm8: str = "") -> Dict[str, float]:
    out: Dict[str, float] = {}
    if not base.is_dir():
        return out
    for name in os.listdir(base):
        m = SECTOR_LADDER_RE.search(name)
        if not m or (wm8 and m.group(1) > wm8):
            continue
        payload = _read_json(base / name)
        if isinstance(payload, dict) and payload.get("limitup_total") is not None:
            try:
                out[m.group(1)] = float(payload["limitup_total"])
            except (TypeError, ValueError):
                pass
    return out


def sector_ladder_totals() -> Dict[str, float]:
    in_replay, wm8 = _sim_watermark()
    base = panel_dir()
    if in_replay:
        if not wm8:
            return {}
        r_key = ("ladder_totals", str(base), wm8, _dir_signature(base, SECTOR_LADDER_RE))
        with _REPLAY_CACHE_LOCK:
            hit_r = _REPLAY_FILE_CACHE.get(r_key)
            if hit_r is not None:
                _REPLAY_FILE_CACHE.move_to_end(r_key)
                return dict(hit_r)
        out_r = _scan_ladder_totals(base, wm8)
        _lru_put(_REPLAY_FILE_CACHE, r_key, dict(out_r))
        return out_r

    cached, now_ts = _FILE_CACHE.get("ladder_totals"), time.time()
    if cached and cached[3] == base and (now_ts - cached[1]) < CACHE_TTL_S:
        return cached[2]
    sig = _dir_signature(base, SECTOR_LADDER_RE)
    if cached and cached[3] == base and cached[0] == sig:
        _FILE_CACHE["ladder_totals"] = (sig, now_ts, cached[2], base)
        return cached[2]
    out = _scan_ladder_totals(base)
    _FILE_CACHE["ladder_totals"] = (sig, now_ts, out, base)
    return out


def _attach_cross_checks(series: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    totals = sector_ladder_totals()
    diffs = [
        {"date": p["date"], "sector_ladder": ref, "sentiment": p["zt_total"]}
        for p in series
        if (ref := totals.get(p["date"])) is not None and p.get("zt_total") is not None and abs(ref - float(p["zt_total"])) > 0.5
    ]
    return {"sector_ladder_files": len(totals), "zt_total_mismatch": diffs[:10], "zt_total_mismatch_n": len(diffs)}


def _base_payload(
    *, today: Optional[Dict[str, Any]], window: List[Dict[str, Any]], full_n: int, n_trade_dates: int,
    promotion: Dict[str, Any], checks: Dict[str, Any], caliber: Dict[str, Any],
    live: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    lv = live or {}
    return {
        "ok": True, "asof": today["date"] if today else None,
        "is_live": bool(lv.get("is_live", False)), "live_phase": lv.get("live_phase", "CLOSE"),
        "live_time": lv.get("live_time"), "live_progress": lv.get("live_progress"),
        "live_early": bool(lv.get("live_early", False)),
        "premium": today.get("premium") if today else None, "preopen_premium": lv.get("preopen_premium"),
        "today": today, "history": window, "history_full_n": full_n, "n_trade_dates": n_trade_dates,
        "window": engine.WINDOW, "base_score": engine.BASE_SCORE,
        "bands": [{"lower": lo, "label": label} for lo, label in engine.BANDS],
        "burst_sign": engine.BURST_SIGN, "min_promotion_sample": engine.MIN_PROMOTION_SAMPLE,
        "caliber_version": engine.CALIBER_VERSION, "caliber_revised": engine.CALIBER_REVISED,
        "caliber_revision_note": engine.CALIBER_REVISION_NOTE,
        "promotion": promotion, "checks": checks, "caliber": caliber,
    }


def _enrich_kline_point(
    point: Dict[str, Any], day_row: Dict[str, Any], *, promo_source: str, is_live: bool,
    live_phase: str, live_time: Optional[str], live_progress: Optional[float], live_early: bool,
    preopen_premium: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    promo_detail = day_row.get("promotions_detail")
    all_zt = (promo_detail or {}).get("all_zt") or {}
    for k in _POINT_DAY_FIELDS:
        point[k] = day_row.get(k)
    point.update({
        "promotion_2b": all_zt.get("rate"), "promotion_base": all_zt.get("base"),
        "promotion_source": promo_source, "promotion_label": engine.PROMOTION_LABEL,
        "promotions_detail": promo_detail, "premium": day_row.get("premium"),
        "is_live": bool(is_live), "live_phase": live_phase, "live_time": live_time,
        "live_progress": live_progress, "live_early": bool(live_early), "preopen_premium": preopen_premium,
    })
    return point


def _build_legacy_sentiment_payload(conn, history_days: int) -> Dict[str, Any]:
    rows = load_sentiment(conn)
    promotions, promo_meta = load_promotions(conn)
    series = engine.score_series(rows, promotions)
    by_date = {r["trade_date"]: r for r in rows}
    for point in series:
        row, sample = by_date.get(point["date"]) or {}, promotions.get(point["date"]) or {}
        for k in _POINT_DAY_FIELDS:
            point[k] = row.get(k)
        point.update({
            "promotion_2b": sample.get("rate"), "promotion_base": sample.get("base"),
            "promotion_source": sample.get("source"), "promotion_label": engine.PROMOTION_LABEL,
            "promotions_detail": None, "premium": None, "is_live": False, "live_phase": "CLOSE",
            "live_time": None, "live_progress": None, "live_early": False, "preopen_premium": None,
        })
    today = series[-1] if series else None
    window = series[-history_days:] if history_days and history_days > 0 else series
    caliber = {
        "version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE,
        "source": "track_pool.db::sentiment (ts=close) + xiaoshi_cache 涨停池（无 kline 回退）",
        "stage": "stage/stage_note 是规则硬判，与打分并列展示、不合并", "window_includes_today": True,
        "burst_formula": "clamp(20 − 炸板率×100, ±20)",
        "promotion_formula": f"clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分",
    }
    return _base_payload(
        today=today, window=window, full_n=len(series), n_trade_dates=len(rows),
        promotion={k: v for k, v in promo_meta.items() if k != "origin"},
        checks=_attach_cross_checks(series), caliber=caliber,
    )


def build_payload(conn, history_days: int = 60, ctx: Any = None, *, now: Optional[_dt.datetime] = None) -> Dict[str, Any]:
    """面板全量数据：今日明细（支持盘中实时）+ 近 N 日序列 + 口径元信息。"""
    tables = _existing_tables(conn)
    in_replay, wm8 = _sim_watermark()

    if "kline" in tables:
        names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
        hist_pkg = _compute_or_load_kline_history(
            conn, history_days=history_days, ctx=ctx, tables=tables, names_map=names_map, names_sig=names_sig,
            eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=in_replay, wm8=wm8,
        )
        if hist_pkg and hist_pkg.get("days"):
            days: List[Dict[str, Any]] = hist_pkg["days"]
            promotions = {
                d["trade_date"]: {"rate": az["rate"], "base": az.get("base"), "source": "kline_calc"}
                for d in days if (az := (d.get("promotions_detail") or {}).get("all_zt") or {}).get("rate") is not None
            }
            series = engine.score_series(days, promotions)
            for point, day_row in zip(series, days):
                _enrich_kline_point(point, day_row, promo_source="kline_calc", is_live=False, live_phase="CLOSE", live_time=None, live_progress=None, live_early=False)

            latest_kline_date = str(hist_pkg.get("max_kline_date") or (days[-1]["trade_date"] if days else ""))
            live = _resolve_live_state(
                ctx, latest_kline_date=latest_kline_date, last_zt_streaks=hist_pkg.get("last_zt_streaks") or {},
                recent_ipo_counts=hist_pkg.get("recent_ipo_counts") or {}, names_map=names_map, in_replay=in_replay, now=now,
            )
            if live["is_live"] and live.get("live_row") is not None:
                live_row = dict(live["live_row"])
                live_row["stage"], live_row["stage_note"] = calc.infer_stage(live_row, days[-1] if days else None)
                az_live = (live_row.get("promotions_detail") or {}).get("all_zt") or {}
                live_pt = engine.score_live_point(live_row, days, promotion_rate=az_live.get("rate"), promotion_base=az_live.get("base"), live_progress=live["live_progress"])
                _enrich_kline_point(live_pt, live_row, promo_source="live_quotes", is_live=True, live_phase=live["live_phase"], live_time=live["live_time"], live_progress=live["live_progress"], live_early=live["live_early"])
                series.append(live_pt)
            elif live["live_phase"] == "PREOPEN" and series:
                series[-1].update({"live_phase": "PREOPEN", "live_time": live["live_time"], "preopen_premium": live["preopen_premium"]})

            today = series[-1] if series else None
            window = series[-history_days:] if history_days and history_days > 0 else series
            promo_dates = [p["date"] for p in series if p.get("promotion_2b") is not None]
            has_premium = any(p.get("premium") is not None for p in series)
            ex_src = hist_pkg.get("ex_div_source") or "none"
            promo_meta = {
                "factor_available": bool(promo_dates), "n_dates": len(promo_dates),
                "first_date": promo_dates[0] if promo_dates else None, "last_date": promo_dates[-1] if promo_dates else None,
                "min_sample": engine.MIN_PROMOTION_SAMPLE, "base_threshold": engine.PROMOTION_BASE, "label": engine.PROMOTION_LABEL,
                "pool_dates": len(series), "pool_first": series[0]["date"] if series else None, "pool_last": series[-1]["date"] if series else None,
                "premium_available": has_premium,
                "premium_reason": "基于沪深非 ST 日线与除权昨收现算昨日全涨停股今日涨幅（含 09:25 竞价溢价），暂不入 6 因子总分" if has_premium else "当前样本不足 2 个相邻交易日，暂无法计算昨日涨停溢价",
                "caliber": f"3C 涨停连板率 = |昨日全涨停 ∩ 今日涨停| / |昨日全涨停|（中性基准 20%，分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分）；副栏并列展示 1进2 与 ≥2板综合",
            }
            caliber = {
                "version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE,
                "source": f"track_pool.db::kline 现算（除权源={ex_src}）+ stock_names.json" + (" + LiveQuoteHub 盘中实时" if live["is_live"] else ""),
                "universe": "仅沪深非 ST A 股（60/68.SH、00/30.SZ，剔北交所/ST/退/上市前5日新股；盘中叠加剔 N/C）" if names_map else "仅沪深 A 股（60/68.SH、00/30.SZ，未提供 stock_names.json 时跳过 ST 名称过滤）",
                "ex_dividend_source": ex_src,
                "st_lookahead_note": "历史回溯按当日 stock_names.json 剔除 ST/退，67 日实测摘戴帽前视偏差约 0.27%",
                "stage": "sentiment.stage 优先，缺失时由现算轻规则兜底；与连续分并列展示、不合并",
                "window_includes_today": True, "live_window_isolated": True,
                "burst_formula": "clamp(20 − 炸板率×100, ±20)；盘中曾涨停 <10 只暂不给分",
                "promotion_formula": f"clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分",
            }
            return _base_payload(today=today, window=window, full_n=len(series), n_trade_dates=len(series), promotion=promo_meta, checks=_attach_cross_checks(series), caliber=caliber, live=live)

    if "sentiment" in tables:
        return _build_legacy_sentiment_payload(conn, history_days)

    return _base_payload(
        today=None, window=[], full_n=0, n_trade_dates=0,
        promotion={"factor_available": False, "n_dates": 0, "min_sample": engine.MIN_PROMOTION_SAMPLE},
        checks={"sector_ladder_files": 0, "zt_total_mismatch": [], "zt_total_mismatch_n": 0},
        caliber={"version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE},
    )


def load_daily_history(conn, *, min_days: int = 260, ctx: Any = None) -> Tuple[List[Dict[str, Any]], str]:
    tables = _existing_tables(conn)
    if "kline" not in tables:
        return [], "none"
    in_replay, wm8 = _sim_watermark()
    names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn, history_days=max(int(min_days) - 60, 200), ctx=ctx, tables=tables, names_map=names_map,
        names_sig=names_sig, eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=in_replay, wm8=wm8,
    )
    days = (hist_pkg or {}).get("days") or []
    if not days:
        return [], "none"
    out: List[Dict[str, Any]] = []
    for d in days:
        az = (d.get("promotions_detail") or {}).get("all_zt") or {}
        pr = az.get("rate")
        out.append({
            "trade_date": str(d.get("trade_date") or ""), "up_cnt": d.get("up_cnt"), "down_cnt": d.get("down_cnt"),
            "zt_total": d.get("zt_total"), "dt_total": d.get("dt_total"), "zt_ever": d.get("zt_ever"),
            "height": d.get("height"), "lb2plus": d.get("lb2plus"),
            "promotion_2b": None if pr is None else round(float(pr) * 100.0, 4), "promotion_base": az.get("base"),
        })
    return out, "emotion_v2"


def prewarm_replay(conn, *, wm8: str, history_days: int = 200, ctx: Any = None) -> Dict[str, Any]:
    w8 = calc.normalize_date8(wm8)
    if not w8:
        return {"ok": False, "reason": "invalid_wm8"}
    tables = _existing_tables(conn)
    if "kline" not in tables:
        return {"ok": False, "reason": "no_kline_table"}
    names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn, history_days=max(int(history_days or 200), 200), ctx=ctx, tables=tables, names_map=names_map,
        names_sig=names_sig, eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=True, wm8=w8,
    )
    return {"ok": bool(hist_pkg and hist_pkg.get("days")), "wm8": w8, "days": len((hist_pkg or {}).get("days") or [])}


def clear_cache() -> None:
    _FILE_CACHE.clear()
    _DAILY_MEM_CACHE.clear()
    _NAMES_MEM_CACHE.clear()
    with _REPLAY_CACHE_LOCK:
        _REPLAY_MEM_CACHE.clear()
        _REPLAY_FILE_CACHE.clear()
