# -*- coding: utf-8 -*-
"""统一实时行情中枢（LiveQuoteHub）：全进程单连接、限频单飞、收盘定格落盘、5分钟滚动涨速。

设计边界：
  1. 唯一底层传输 = `app.core.quotes.call(...)`（绝不另起第二个 `TdxClient`）。
  2. 分组限频 + 单飞（singleflight）：
     · `ashares`：`quotes.list_by_category("沪深A股")`（80/页，约 1.3s），盘中 ≥60s/轮；
     · `etfs`：`etf_snapshot_latest ∪ watchlist ∪ real_positions`（兜底 `codes.etfs`）分批 80 `get_snapshots`，盘中 ≥60s/轮；
     · `indices`：15 只核心指数 + 880005/880006/880009 广度伪指数，单批 `get_snapshots`，盘中 ≥15s/轮；
     · `adhoc`：未命中代码合并分批 80 `get_snapshots(..., on_missing="skip")`，单码 15s TTL。
  3. 三态与零拥堵：
     · `pre_open` (<09:25) 与 `non_trading`：绝不发 RPC；默认返回空叠加（仅显式指定 `for_date` 时只读磁盘缓存）。
     · 午休（11:33–12:57）：若当日已采过 >=11:30 快照则 0 RPC。
     · 收盘定格（>=15:00:30）：每组最多再采 1 次最终收盘快照，置 `frozen_close=True` 并原子落盘，当日余下时间 0 RPC。
  4. 失败退避（30s）+ 非破坏性更新：任何失败/空回报绝不清空内存或磁盘上已有的有效行情。
  5. 5 分钟滚动环形缓存（`pct_5m`）：按交易开市连续秒数（午休折叠在 7200s）跨午休计算 5 分钟涨速，
     冷启动前 5 分钟若 A 股带有效 `rise_speed`（|v|<35）可作降级源（`pct_5m_source="tdx_rise_speed"`），
     其余无历史时返 `None`（绝不伪造 0.0）。
  6. 磁盘缓存落在 `data/panel_v2/_cache/live_quotes/`（已在 `arch_guard._OUT_INFRA_DIRS` 白名单内），
     绝不写生产 `data/panel/`。
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import json
import logging
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

try:
    import orjson as _orjson
except ImportError:  # pragma: no cover - stdlib fallback
    _orjson = None  # type: ignore[assignment]

from app.core import paths, trade_clock

logger = logging.getLogger("panel_v2.core.live_quotes")

# ---------------------------------------------------------------- 常量

CORE_INDICES: tuple[str, ...] = (
    "sh000001",
    "sz399001",
    "sz399006",
    "sh000688",
    "sh000016",
    "sh000300",
    "sh000905",
    "sh000852",
    "sz399106",
    "sz399303",
    "sh880008",
    "sh880005",
    "sh880006",
    "sh880009",
)

CORE_INDICES_TS: frozenset[str] = frozenset({
    "000001.SH",
    "399001.SZ",
    "399006.SZ",
    "000688.SH",
    "000016.SH",
    "000300.SH",
    "000905.SH",
    "000852.SH",
    "399106.SZ",
    "399303.SZ",
    "880008.SH",
    "880005.SH",
    "880006.SH",
    "880009.SH",
})

# 广度伪指数：last/open/high/low 存的是涨跌/停板家数或中位映射值，可能为 0 且不适用常规零价拒收
BREADTH_PSEUDO_CODES: frozenset[str] = frozenset({"880005.SH", "880006.SH", "880009.SH"})

ASHARES_INTERVAL_S = 60.0
ETFS_INTERVAL_S = 60.0
INDICES_INTERVAL_S = 15.0
ADHOC_TTL_S = 15.0
FAIL_BACKOFF_S = 30.0
ETF_STAGGER_S = 15.0

DISK_SAVE_INTERVAL_S = 30.0
RING_SAVE_INTERVAL_S = 60.0
CACHE_KEEP_DAYS = 7

SNAP_BATCH_SIZE = 80
CATEGORY_PAGE_SIZE = 80
CATEGORY_MAX_PAGES = 200

RING_MAX_FRAMES_STOCK = 16
RING_MAX_FRAMES_INDEX = 40
RING_DISK_FRAMES = 8
RING_TARGET_S = 300.0
RING_WIN_MIN_S = 210.0
RING_WIN_MAX_S = 390.0

CLOSE_FREEZE_HMS = (15, 0, 30)
LUNCH_START_HM = (11, 33)
LUNCH_END_HM = (12, 57)
MORNING_CLOSE_HM = (11, 30)

MAX_WAIT_S = 2.0
LOOP_TICK_S = 5.0
OFFSESSION_TICK_S = 60.0
DISK_SCHEMA_VERSION = 1

_ETF_SH_PREFIXES = ("50", "51", "52", "53", "56", "58")
_ETF_SZ_PREFIXES = ("15", "16", "18")

_GROUP_INTERVALS: dict[str, float] = {
    "ashares": ASHARES_INTERVAL_S,
    "etfs": ETFS_INTERVAL_S,
    "indices": INDICES_INTERVAL_S,
}


# ---------------------------------------------------------------- 纯辅助函数


def _cache_dir() -> Path:
    """动态取缓存目录（允许测试 monkeypatch `paths.OUT_DIR`）。"""
    return paths.OUT_DIR / "_cache" / "live_quotes"


def _is_finite(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _to_float(val: Any) -> float | None:
    if not _is_finite(val):
        return None
    return float(val)


def _is_etf_ts(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    sfx_u = sfx.upper()
    if sfx_u == "SH":
        return body.startswith(_ETF_SH_PREFIXES)
    if sfx_u == "SZ":
        return body.startswith(_ETF_SZ_PREFIXES)
    return False


def _quotes_mod():
    from app.core import quotes as _q  # noqa: PLC0415 - 避免与 quotes 顶层重导出环依赖

    return _q


def _normalize_glb(code: Any) -> str | None:
    return _quotes_mod().normalize(str(code or ""))


def _to_ts_code(code: Any) -> str | None:
    return _quotes_mod().to_ts_code(str(code or ""))


def _extract_records(res: Any) -> list[Any]:
    """兼容 list/tuple（eltdx get_snapshots 实际返回）与含 .records / .snapshots 的包装对象。"""
    if res is None:
        return []
    if isinstance(res, (list, tuple)):
        return list(res)
    for attr in ("records", "snapshots"):
        val = getattr(res, attr, None)
        if val is not None:
            return list(val)
    return []


def _extract_quote_time(rec: Any, asof_str: str, phase: str) -> str:
    """提取合法 `HH:MM:SS` 行情时间；0x054B/0x054C 原始时间字段异常时用采集墙钟兜底。"""
    raw_qt = getattr(rec, "quote_time", None)
    if isinstance(raw_qt, str):
        s = raw_qt.strip()
        if len(s) >= 19 and s[10] in (" ", "T"):
            s = s[11:19]
        if len(s) == 8 and s[2] == ":" and s[5] == ":":
            try:
                hh, mm, ss = int(s[0:2]), int(s[3:5]), int(s[6:8])
                if 0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60:
                    return s
            except ValueError:
                pass
    for attr in ("update_time_raw", "server_time_raw", "time_raw"):
        raw = getattr(rec, attr, None)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            iv = int(raw)
        except (TypeError, ValueError):
            continue
        if 90000 <= iv <= 155959:
            s6 = f"{iv:06d}"
            hh, mm, ss = int(s6[0:2]), int(s6[2:4]), int(s6[4:6])
            if 0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60:
                return f"{hh:02d}:{mm:02d}:{ss:02d}"
    if phase == "post_close":
        return "15:00:00"
    if len(asof_str) >= 19:
        return asof_str[11:19]
    return "15:00:00"


def _parse_eltdx_record(
    rec: Any,
    *,
    asof_str: str,
    phase: str,
    source: str,
) -> tuple[str, dict[str, Any], float | None] | None:
    """将 eltdx `CategoryQuoteRecord` / `QuoteSnapshot` 归一为标准行情记录 + 可选 tdx rise_speed。"""
    raw_code = getattr(rec, "full_code", None)
    if not raw_code:
        exch = getattr(rec, "exchange", None)
        code = getattr(rec, "code", None)
        if exch and code:
            raw_code = f"{exch}{code}"
        else:
            raw_code = code
    ts_code = _to_ts_code(raw_code)
    if not ts_code:
        return None

    last = _to_float(getattr(rec, "last_price", None))
    pre = _to_float(getattr(rec, "pre_close_price", None))
    if pre is None:
        pre = _to_float(getattr(rec, "last_close_price", None))
    open_px = _to_float(getattr(rec, "open_price", None))
    high_px = _to_float(getattr(rec, "high_price", None))
    low_px = _to_float(getattr(rec, "low_price", None))
    vol = _to_float(getattr(rec, "total_hand", None))
    if vol is None:
        vol = _to_float(getattr(rec, "volume", None))
    amt = _to_float(getattr(rec, "amount", None))

    is_pseudo = ts_code in BREADTH_PSEUDO_CODES
    if is_pseudo:
        if last is None or last < 0:
            return None
    else:
        if last is None or last <= 0 or pre is None or pre <= 0:
            return None

    pct: float | None = None
    change_pct: float | None = None
    if pre is not None and pre > 0 and last is not None:
        raw_pct = (last - pre) / pre * 100.0
        pct = round(raw_pct, 2)
        change_pct = round(raw_pct, 4)

    rise_speed = _to_float(getattr(rec, "rise_speed", None))
    if rise_speed is not None and abs(rise_speed) >= 35.0:
        rise_speed = None

    quote_rec: dict[str, Any] = {
        "code": ts_code,
        "price": round(last, 4) if last is not None else None,
        "pre_close": round(pre, 4) if pre is not None else None,
        "pct": pct,
        "change_pct": change_pct,
        "pct_5m": None,
        "pct_5m_source": None,
        "open": round(open_px, 4) if open_px is not None else None,
        "high": round(high_px, 4) if high_px is not None else None,
        "low": round(low_px, 4) if low_px is not None else None,
        "volume": round(vol, 2) if vol is not None else None,
        "amount": round(amt, 2) if amt is not None else None,
        "quote_time": _extract_quote_time(rec, asof_str, phase),
        "asof": asof_str,
        "source": source,
    }
    return ts_code, quote_rec, rise_speed


def _compute_pct_5m_from_ring(
    frames: Sequence[tuple[float, dict[str, float]]],
    t_now: float,
    code: str,
    price: float | None,
    tdx_rise_speed: float | None,
) -> tuple[float | None, str | None]:
    """根据交易连续秒数环形缓存计算 5 分钟涨速；无 5m 历史时按口径降级。"""
    if price is not None and price > 0 and frames:
        t_target = t_now - RING_TARGET_S
        t_min = t_now - RING_WIN_MAX_S
        t_max = t_now - RING_WIN_MIN_S

        lo_t: float | None = None
        lo_p: float | None = None
        hi_t: float | None = None
        hi_p: float | None = None

        for ft, fmap in frames:
            if ft < t_min or ft > t_max:
                continue
            fp = fmap.get(code)
            if fp is None or fp <= 0:
                continue
            if ft <= t_target:
                if lo_t is None or ft > lo_t:
                    lo_t, lo_p = ft, fp
            if ft >= t_target:
                if hi_t is None or ft < hi_t:
                    hi_t, hi_p = ft, fp

        ref_price: float | None = None
        if lo_t is not None and hi_t is not None and lo_p is not None and hi_p is not None:
            if hi_t == lo_t:
                ref_price = lo_p
            else:
                weight = (t_target - lo_t) / (hi_t - lo_t)
                ref_price = lo_p + weight * (hi_p - lo_p)
        elif lo_t is not None and lo_p is not None:
            ref_price = lo_p
        elif hi_t is not None and hi_p is not None:
            ref_price = hi_p

        if ref_price is not None and ref_price > 0:
            val = round((price - ref_price) / ref_price * 100.0, 2)
            return val, "ring_5m"

    if tdx_rise_speed is not None and _is_finite(tdx_rise_speed) and abs(float(tdx_rise_speed)) < 35.0:
        return round(float(tdx_rise_speed), 2), "tdx_rise_speed"
    return None, None


def _dumps_json_bytes(obj: Any) -> bytes:
    if _orjson is not None:
        return _orjson.dumps(obj)
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _loads_json_bytes(raw: bytes) -> Any:
    if _orjson is not None:
        return _orjson.loads(raw)
    return json.loads(raw.decode("utf-8"))


def _atomic_write_json(target: Path, payload: Any) -> bool:
    tmp = target.with_name(f"{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        data = _dumps_json_bytes(payload)
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
        for attempt in range(5):
            try:
                os.replace(tmp, target)
                return True
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.02 * (attempt + 1))
        return False
    except OSError as exc:
        logger.warning("live_quotes 落盘失败 %s: %s", target, exc)
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
        return False


def _read_json_optional(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        return _loads_json_bytes(path.read_bytes())
    except Exception:  # noqa: BLE001
        return None


def _pack_quote_row(rec: dict[str, Any], group: str) -> list[Any]:
    return [
        rec.get("price"),
        rec.get("pre_close"),
        rec.get("pct"),
        rec.get("change_pct"),
        rec.get("pct_5m"),
        rec.get("pct_5m_source"),
        rec.get("open"),
        rec.get("high"),
        rec.get("low"),
        rec.get("volume"),
        rec.get("amount"),
        rec.get("quote_time"),
        rec.get("asof"),
        rec.get("source"),
        group,
    ]


def _unpack_quote_row(ts_code: str, row: Any) -> tuple[dict[str, Any], str] | None:
    if isinstance(row, dict):
        rec = dict(row)
        rec.setdefault("code", ts_code)
        grp = str(rec.pop("_group", "") or ("indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "ashares")))
        return rec, grp
    if not isinstance(row, (list, tuple)) or len(row) < 14:
        return None
    grp = str(row[14]) if len(row) > 14 and row[14] else (
        "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "ashares")
    )
    rec = {
        "code": ts_code,
        "price": row[0],
        "pre_close": row[1],
        "pct": row[2],
        "change_pct": row[3],
        "pct_5m": row[4],
        "pct_5m_source": row[5],
        "open": row[6],
        "high": row[7],
        "low": row[8],
        "volume": row[9],
        "amount": row[10],
        "quote_time": row[11],
        "asof": row[12],
        "source": row[13] or "live_quotes:disk",
    }
    return rec, grp


# ---------------------------------------------------------------- 分组状态


@dataclass
class _GroupState:
    name: str
    min_interval_s: float
    inflight: bool = False
    inflight_event: threading.Event | None = None
    last_ok_mono: float = 0.0
    last_ok_at: str | None = None
    last_ok_hm: tuple[int, int] | None = None
    last_fail_mono: float = 0.0
    sweep_count: int = 0
    error_count: int = 0
    last_error: str | None = None
    frozen_close: bool = False


# ---------------------------------------------------------------- LiveQuoteHub


class LiveQuoteHub:
    """全进程唯一实时行情缓存中枢（线程安全，限频单飞，盘后定格零轮询）。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._disk_lock = threading.Lock()
        self._trade_date: str | None = None
        self._asof: str | None = None
        self._source_tag: str = "live_quotes:empty"

        self._quotes: dict[str, dict[str, Any]] = {}
        self._code_group: dict[str, str] = {}
        self._rings: dict[str, deque[tuple[float, dict[str, float]]]] = {
            "ashares": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "etfs": deque(maxlen=RING_MAX_FRAMES_STOCK),
            "indices": deque(maxlen=RING_MAX_FRAMES_INDEX),
        }
        self._groups: dict[str, _GroupState] = {
            "ashares": _GroupState("ashares", ASHARES_INTERVAL_S),
            "etfs": _GroupState("etfs", ETFS_INTERVAL_S),
            "indices": _GroupState("indices", INDICES_INTERVAL_S),
            "adhoc": _GroupState("adhoc", ADHOC_TTL_S),
        }
        self._adhoc_seen: dict[str, float] = {}
        self._etf_universe_date: str | None = None
        self._etf_universe: list[str] = []

        self._last_disk_save_mono: float = 0.0
        self._last_disk_save_at: str | None = None
        self._last_ring_save_mono: float = 0.0
        self._last_ring_save_at: str | None = None
        self._pruned_date: str | None = None

        self._stop_evt: threading.Event | None = None
        self._thread: threading.Thread | None = None
        self._started: bool = False

    # ------------------------------------------------------------ 生命周期

    def start(self) -> None:
        """启动后台定时刷新线程（幂等；只由 main.py lifespan 按环境变量启动）。"""
        with self._lock:
            if self._started and self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt = threading.Event()
            self._started = True
            th = threading.Thread(
                target=self._bg_loop,
                args=(self._stop_evt,),
                name="panel-v2-live-quotes",
                daemon=True,
            )
            self._thread = th
        th.start()
        logger.info("LiveQuoteHub 后台采集循环已启动")

    def stop(self) -> None:
        """停止后台线程（幂等，不抛）。"""
        with self._lock:
            if not self._started:
                return
            self._started = False
            evt = self._stop_evt
            th = self._thread
            self._thread = None
        if evt is not None:
            evt.set()
        if th is not None and th is not threading.current_thread():
            try:
                th.join(timeout=2.0)
            except Exception:  # noqa: BLE001
                pass
        logger.info("LiveQuoteHub 后台采集循环已停止")

    def _next_loop_wait_s(self, now: _dt.datetime | None = None) -> float:
        """动态休眠：非交易日、早盘 09:23 前、盘后三组全定格后降频至 60s，其余保持 5s。"""
        cur = now or _dt.datetime.now()
        phase = trade_clock.market_phase(cur)
        if phase == "non_trading":
            return OFFSESSION_TICK_S
        if phase == "pre_open":
            return OFFSESSION_TICK_S if (cur.hour, cur.minute) < (9, 23) else LOOP_TICK_S
        if phase == "post_close":
            with self._lock:
                all_frozen = all(self._groups[k].frozen_close for k in ("ashares", "etfs", "indices"))
            if all_frozen:
                return OFFSESSION_TICK_S
        return LOOP_TICK_S

    def _bg_loop(self, evt: threading.Event) -> None:
        while not evt.is_set():
            try:
                self._bg_tick()
            except Exception:  # noqa: BLE001 - 后台线程不许死
                logger.exception("LiveQuoteHub 后台巡检异常")
            evt.wait(self._next_loop_wait_s())

    def _bg_tick(self, now: _dt.datetime | None = None) -> None:
        cur = now or _dt.datetime.now()
        phase = trade_clock.market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            return
        today8 = cur.strftime("%Y%m%d")
        with self._lock:
            self._ensure_day_locked(today8, cur)

        now_mono = time.monotonic()
        # 1. 核心指数（每 15s）
        if self._should_sweep_group("indices", cur, now_mono):
            self._trigger_group_sweep("indices", cur, wait_s=0.0)
        # 2. 全A 股票（每 60s）
        if self._should_sweep_group("ashares", cur, now_mono):
            self._trigger_group_sweep("ashares", cur, wait_s=0.0)
        # 3. 活跃 ETF（每 60s，与 ashares 错峰 15s 避免并发脉冲）
        if self._should_sweep_group("etfs", cur, now_mono):
            with self._lock:
                ash = self._groups["ashares"]
                ash_recent = ash.inflight or (
                    ash.last_ok_mono > 0 and (now_mono - ash.last_ok_mono) < ETF_STAGGER_S
                )
            if not ash_recent or self._is_close_freeze_window(cur):
                self._trigger_group_sweep("etfs", cur, wait_s=0.0)

    # ------------------------------------------------------------ 跨日切换与磁盘恢复

    def _reset_day_state_locked(self, date8: str) -> None:
        self._trade_date = date8
        self._asof = None
        self._source_tag = "live_quotes:empty"
        self._quotes.clear()
        self._code_group.clear()
        for ring in self._rings.values():
            ring.clear()
        for grp in self._groups.values():
            grp.last_ok_mono = 0.0
            grp.last_ok_at = None
            grp.last_ok_hm = None
            grp.last_fail_mono = 0.0
            grp.last_error = None
            grp.frozen_close = False
        self._adhoc_seen.clear()
        self._etf_universe_date = None
        self._etf_universe = []
        self._last_disk_save_mono = 0.0
        self._last_ring_save_mono = 0.0

    def _ensure_day_locked(self, today8: str, cur: _dt.datetime) -> None:
        if self._trade_date == today8:
            return
        self._reset_day_state_locked(today8)
        loaded = self._load_disk_locked(today8)
        self._load_ring_disk_locked(today8)
        if not loaded:
            self._seed_from_panel_disk_locked(today8)
        self._prune_old_cache_files(cur)

    def _quotes_file(self, date8: str) -> Path:
        return _cache_dir() / f"live_quotes_{date8}.json"

    def _ring_file(self, date8: str) -> Path:
        return _cache_dir() / f"live_ring_{date8}.json"

    def _load_disk_locked(self, date8: str) -> bool:
        doc = _read_json_optional(self._quotes_file(date8))
        if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
            return False
        raw_quotes = doc.get("quotes")
        if not isinstance(raw_quotes, dict) or not raw_quotes:
            return False
        loaded = 0
        for raw_code, row in raw_quotes.items():
            ts_code = _to_ts_code(raw_code)
            if not ts_code:
                continue
            unpacked = _unpack_quote_row(ts_code, row)
            if unpacked is None:
                continue
            rec, grp = unpacked
            self._quotes[ts_code] = rec
            self._code_group[ts_code] = grp
            loaded += 1
        if loaded == 0:
            return False
        self._asof = str(doc.get("asof") or "") or None
        self._source_tag = "live_quotes:disk"
        fc = doc.get("frozen_close")
        if isinstance(fc, dict):
            for name, flag in fc.items():
                if name in self._groups:
                    self._groups[name].frozen_close = bool(flag)
        elif isinstance(fc, bool) and fc:
            for name in ("ashares", "etfs", "indices"):
                self._groups[name].frozen_close = True
        return True

    def _load_ring_disk_locked(self, date8: str) -> None:
        doc = _read_json_optional(self._ring_file(date8))
        if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
            return
        groups_doc = doc.get("groups")
        if not isinstance(groups_doc, dict):
            return
        for grp_name, frames in groups_doc.items():
            if grp_name not in self._rings or not isinstance(frames, list):
                continue
            ring = self._rings[grp_name]
            ring.clear()
            for item in frames[-ring.maxlen:]:
                if not isinstance(item, (list, tuple)) or len(item) != 2:
                    continue
                t_val = _to_float(item[0])
                raw_map = item[1]
                if t_val is None or not isinstance(raw_map, dict):
                    continue
                clean_map: dict[str, float] = {}
                for k, v in raw_map.items():
                    fv = _to_float(v)
                    if fv is not None and fv > 0:
                        clean_map[str(k)] = fv
                if clean_map:
                    ring.append((t_val, clean_map))

    def _seed_from_panel_disk_locked(self, today8: str) -> None:
        """冷启动且无今日自有缓存时，只读当日 intraday.json / watchlist_quotes.json 做被动种子。"""
        seeded = 0
        latest_asof: str | None = None

        # 1. intraday.json（仅当日）
        intraday_doc = _read_json_optional(paths.PANEL_DIR / "intraday.json")
        if isinstance(intraday_doc, dict):
            meta = intraday_doc.get("meta") if isinstance(intraday_doc.get("meta"), dict) else {}
            if trade_clock.normalize_date8(meta.get("trade_date")) == today8:
                gen_at = str(meta.get("generated_at") or "") or None
                for row in (intraday_doc.get("market_quotes") or []):
                    if not isinstance(row, dict):
                        continue
                    ts_code = _to_ts_code(row.get("code"))
                    price = _to_float(row.get("price"))
                    if not ts_code or price is None or price <= 0:
                        continue
                    chg = _to_float(row.get("change_pct"))
                    pre = None
                    if chg is not None and (1.0 + chg / 100.0) != 0:
                        pre = round(price / (1.0 + chg / 100.0), 4)
                    qt_raw = str(row.get("quote_time") or "")
                    qt = qt_raw[11:19] if len(qt_raw) >= 19 else (qt_raw if len(qt_raw) == 8 else (gen_at[11:19] if gen_at and len(gen_at) >= 19 else None))
                    self._quotes[ts_code] = {
                        "code": ts_code,
                        "price": round(price, 4),
                        "pre_close": pre,
                        "pct": round(chg, 2) if chg is not None else None,
                        "change_pct": round(chg, 4) if chg is not None else None,
                        "pct_5m": None,
                        "pct_5m_source": None,
                        "open": None,
                        "high": None,
                        "low": None,
                        "volume": _to_float(row.get("volume")),
                        "amount": _to_float(row.get("amount")),
                        "quote_time": qt,
                        "asof": gen_at or qt_raw or None,
                        "source": "seed:intraday",
                    }
                    self._code_group[ts_code] = "indices" if ts_code in CORE_INDICES_TS else "adhoc"
                    seeded += 1
                    if gen_at and (latest_asof is None or gen_at > latest_asof):
                        latest_asof = gen_at

        # 2. watchlist_quotes.json（仅当日）
        wq_doc = _read_json_optional(paths.PANEL_DIR / "watchlist_quotes.json")
        if isinstance(wq_doc, dict) and trade_clock.normalize_date8(wq_doc.get("asof")) == today8:
            wq_asof = str(wq_doc.get("asof") or "") or None
            for raw_code, row in (wq_doc.get("quotes") or {}).items():
                if not isinstance(row, dict):
                    continue
                ts_code = _to_ts_code(raw_code)
                price = _to_float(row.get("price"))
                if not ts_code or price is None or price <= 0:
                    continue
                pre = _to_float(row.get("pre_close"))
                chg = _to_float(row.get("change_pct"))
                if pre is None and chg is not None and (1.0 + chg / 100.0) != 0:
                    pre = round(price / (1.0 + chg / 100.0), 4)
                if chg is None and pre is not None and pre > 0:
                    chg = (price - pre) / pre * 100.0
                qt = row.get("quote_time")
                if not isinstance(qt, str) or len(qt) < 5:
                    qt = wq_asof[11:19] if wq_asof and len(wq_asof) >= 19 else None
                self._quotes[ts_code] = {
                    "code": ts_code,
                    "price": round(price, 4),
                    "pre_close": round(pre, 4) if pre is not None else None,
                    "pct": round(chg, 2) if chg is not None else None,
                    "change_pct": round(chg, 4) if chg is not None else None,
                    "pct_5m": None,
                    "pct_5m_source": None,
                    "open": _to_float(row.get("open")),
                    "high": _to_float(row.get("high")),
                    "low": _to_float(row.get("low")),
                    "volume": _to_float(row.get("volume")),
                    "amount": _to_float(row.get("amount")),
                    "quote_time": qt,
                    "asof": wq_asof,
                    "source": "seed:watchlist_quotes",
                }
                if ts_code not in self._code_group:
                    self._code_group[ts_code] = "etfs" if _is_etf_ts(ts_code) else "ashares"
                seeded += 1
                if wq_asof and (latest_asof is None or wq_asof > latest_asof):
                    latest_asof = wq_asof

        if seeded > 0:
            self._asof = latest_asof
            self._source_tag = "live_quotes:seed"

    def _prune_old_cache_files(self, cur: _dt.datetime) -> None:
        today8 = cur.strftime("%Y%m%d")
        if self._pruned_date == today8:
            return
        self._pruned_date = today8
        cutoff = (cur.date() - _dt.timedelta(days=CACHE_KEEP_DAYS)).strftime("%Y%m%d")
        cdir = _cache_dir()
        if not cdir.is_dir():
            return
        for pat in ("live_quotes_*.json", "live_ring_*.json"):
            try:
                for p in cdir.glob(pat):
                    stem = p.stem
                    d8 = stem.rsplit("_", 1)[-1]
                    if len(d8) == 8 and d8.isdigit() and d8 < cutoff:
                        try:
                            p.unlink()
                        except OSError:
                            pass
            except OSError:
                pass

    def _persist_disk_if_due(self, cur: _dt.datetime, *, force_quotes: bool = False) -> None:
        today8 = cur.strftime("%Y%m%d")
        stamp = cur.strftime("%Y-%m-%d %H:%M:%S")
        phase = trade_clock.market_phase(cur)

        # 严格锁序：_disk_lock -> _lock，保证落盘串行且永不被旧快照覆盖，且写盘时不持 _lock
        with self._disk_lock:
            now_mono = time.monotonic()
            quotes_payload = None
            ring_payload = None
            q_path: Path | None = None
            r_path: Path | None = None
            with self._lock:
                if self._trade_date != today8 or not self._quotes:
                    return
                if force_quotes or (now_mono - self._last_disk_save_mono) >= DISK_SAVE_INTERVAL_S:
                    self._last_disk_save_mono = now_mono
                    q_path = self._quotes_file(today8)
                    packed = {
                        code: _pack_quote_row(rec, self._code_group.get(code, "ashares"))
                        for code, rec in self._quotes.items()
                    }
                    counts: dict[str, int] = {}
                    for grp in self._code_group.values():
                        counts[grp] = counts.get(grp, 0) + 1
                    quotes_payload = {
                        "version": DISK_SCHEMA_VERSION,
                        "trade_date": today8,
                        "asof": self._asof or stamp,
                        "phase": phase,
                        "frozen_close": {
                            k: self._groups[k].frozen_close for k in ("ashares", "etfs", "indices")
                        },
                        "groups": counts,
                        "quotes": packed,
                    }
                if force_quotes or (now_mono - self._last_ring_save_mono) >= RING_SAVE_INTERVAL_S:
                    has_ring = any(bool(r) for r in self._rings.values())
                    if has_ring:
                        self._last_ring_save_mono = now_mono
                        r_path = self._ring_file(today8)
                        ring_payload = {
                            "version": DISK_SCHEMA_VERSION,
                            "trade_date": today8,
                            "saved_at": stamp,
                            "groups": {
                                name: [[t, dict(fmap)] for t, fmap in list(ring)[-RING_DISK_FRAMES:]]
                                for name, ring in self._rings.items()
                                if ring
                            },
                        }

            if quotes_payload is not None and q_path is not None:
                if _atomic_write_json(q_path, quotes_payload):
                    with self._lock:
                        self._last_disk_save_at = stamp
            if ring_payload is not None and r_path is not None:
                if _atomic_write_json(r_path, ring_payload):
                    with self._lock:
                        self._last_ring_save_at = stamp

    # ------------------------------------------------------------ 调度判定

    @staticmethod
    def _is_close_freeze_window(cur: _dt.datetime) -> bool:
        return (cur.hour, cur.minute, cur.second) >= CLOSE_FREEZE_HMS

    @staticmethod
    def _is_lunch_break(cur: _dt.datetime) -> bool:
        hm = (cur.hour, cur.minute)
        return LUNCH_START_HM <= hm <= LUNCH_END_HM

    def _should_sweep_group(self, group: str, cur: _dt.datetime, now_mono: float) -> bool:
        phase = trade_clock.market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            return False
        with self._lock:
            st = self._groups.get(group)
            if st is None:
                return False
            if st.frozen_close:
                return False
            if st.inflight:
                return False
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < FAIL_BACKOFF_S:
                return False
            # 盘后（>= 15:00:30）：每组最多补采 1 次收盘定格，采完即 frozen_close=True
            if self._is_close_freeze_window(cur):
                return True
            # 午休（11:33–12:57）：若当日已采过 >=11:30 快照则 0 RPC
            if self._is_lunch_break(cur):
                if st.last_ok_hm is not None and st.last_ok_hm >= MORNING_CLOSE_HM:
                    return False
                # 冷启动午休期间允许采 1 次上午收盘价
                return st.last_ok_mono == 0.0
            # 连续竞价窗口（含 15:00:00–15:00:29）
            if not trade_clock.in_continuous_session(cur):
                return False
            if st.last_ok_mono == 0.0:
                return True
            return (now_mono - st.last_ok_mono) >= st.min_interval_s

    def _trigger_group_sweep(
        self,
        group: str,
        cur: _dt.datetime,
        *,
        wait_s: float = 0.0,
    ) -> threading.Event | None:
        now_mono = time.monotonic()
        ev: threading.Event | None = None
        is_leader = False
        with self._lock:
            st = self._groups[group]
            if st.frozen_close:
                return None
            if st.inflight:
                ev = st.inflight_event
            elif self._should_sweep_group(group, cur, now_mono):
                ev = threading.Event()
                st.inflight = True
                st.inflight_event = ev
                is_leader = True
            else:
                return None

        if is_leader:
            th = threading.Thread(
                target=self._run_group_sweep,
                args=(group, cur, ev),
                name=f"panel-v2-lq-{group}",
                daemon=True,
            )
            th.start()

        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))
        return ev

    def sweep_group(self, group: str, now: _dt.datetime | None = None) -> int:
        """同步执行单组采集（主要供单测或显式预热调用；仍受限频/单飞与收盘冻结约束）。"""
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            return 0
        cur = now or _dt.datetime.now()
        phase = trade_clock.market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            return 0
        today8 = cur.strftime("%Y%m%d")
        with self._lock:
            self._ensure_day_locked(today8, cur)
            st = self._groups.get(group)
            if st is None or st.frozen_close:
                return 0
            if st.inflight:
                ev = st.inflight_event
                is_leader = False
            else:
                ev = threading.Event()
                st.inflight = True
                st.inflight_event = ev
                is_leader = True
        if not is_leader:
            if ev is not None:
                ev.wait(timeout=MAX_WAIT_S)
            return 0
        return self._run_group_sweep(group, cur, ev)

    def _run_group_sweep(
        self,
        group: str,
        cur: _dt.datetime,
        ev: threading.Event | None,
    ) -> int:
        today8 = cur.strftime("%Y%m%d")
        asof_str = cur.strftime("%Y-%m-%d %H:%M:%S")
        phase = trade_clock.market_phase(cur)
        freeze_this = self._is_close_freeze_window(cur)
        updated = 0
        err_msg: str | None = None
        try:
            if group == "ashares":
                parsed = self._fetch_ashares(asof_str, phase)
            elif group == "etfs":
                parsed = self._fetch_etfs(today8, asof_str, phase)
            elif group == "indices":
                parsed = self._fetch_indices(asof_str, phase)
            else:
                parsed = []

            if parsed:
                updated = self._commit_records(
                    group=group,
                    today8=today8,
                    cur=cur,
                    asof_str=asof_str,
                    parsed=parsed,
                    freeze_close=freeze_this,
                )
            else:
                err_msg = "empty_response"

            if updated > 0:
                ok_mono = time.monotonic()
                with self._lock:
                    st = self._groups[group]
                    st.last_ok_mono = ok_mono
                    st.last_ok_at = asof_str
                    st.last_ok_hm = (cur.hour, cur.minute)
                    st.last_fail_mono = 0.0
                    st.sweep_count += 1
                    st.last_error = None
                    if freeze_this:
                        st.frozen_close = True
                # 必须在 ev.set() 之前完成落盘，确保冷启动等待方醒来即可从盘读取且零竞态
                self._persist_disk_if_due(cur, force_quotes=freeze_this)
        except Exception as exc:  # noqa: BLE001 - 非破坏性降级
            err_msg = f"{type(exc).__name__}: {exc}"
            logger.warning("LiveQuoteHub %s 采集失败: %s", group, err_msg)
        finally:
            with self._lock:
                st = self._groups[group]
                if updated == 0:
                    st.last_fail_mono = time.monotonic()
                    st.error_count += 1
                    st.last_error = err_msg or "no_valid_records"
                st.inflight = False
                if st.inflight_event is ev:
                    st.inflight_event = None
                if ev is not None:
                    ev.set()

        return updated

    # ------------------------------------------------------------ 底层拉取（仅走 quotes.call）

    def _fetch_ashares(
        self,
        asof_str: str,
        phase: str,
    ) -> list[tuple[str, dict[str, Any], float | None]]:
        qmod = _quotes_mod()
        out: list[tuple[str, dict[str, Any], float | None]] = []
        seen: set[str] = set()
        start = 0
        for _ in range(CATEGORY_MAX_PAGES):
            page = qmod.call(
                "quotes.list_by_category",
                "沪深A股",
                sort_by="代码",
                start=start,
                count=CATEGORY_PAGE_SIZE,
                ascending=True,
            )
            recs = _extract_records(page)
            if not recs:
                break
            for rec in recs:
                parsed = _parse_eltdx_record(
                    rec, asof_str=asof_str, phase=phase, source="eltdx:live_hub"
                )
                if parsed is None:
                    continue
                ts_code = parsed[0]
                if ts_code in seen:
                    continue
                seen.add(ts_code)
                out.append(parsed)
            start += len(recs)
            if len(recs) < CATEGORY_PAGE_SIZE:
                break
        return out

    def _build_etf_universe(self, today8: str) -> list[str]:
        with self._lock:
            if self._etf_universe_date == today8 and self._etf_universe:
                return list(self._etf_universe)

        glbs: list[str] = []
        seen: set[str] = set()

        def _add(raw_code: Any, *, require_etf_prefix: bool) -> None:
            g = _normalize_glb(raw_code)
            if not g or g in seen:
                return
            ts = _to_ts_code(g)
            if not ts:
                return
            if require_etf_prefix and not _is_etf_ts(ts):
                return
            seen.add(g)
            glbs.append(g)

        # 1. etf_snapshot_latest.json
        etf_doc = _read_json_optional(paths.PANEL_DIR / "etf_snapshot_latest.json")
        if isinstance(etf_doc, dict):
            for row in (etf_doc.get("rows") or []):
                if isinstance(row, dict) and row.get("code"):
                    _add(row["code"], require_etf_prefix=False)

        # 2. watchlist.json
        wl_doc = _read_json_optional(paths.PANEL_DIR / "watchlist.json")
        if isinstance(wl_doc, dict):
            for item in (wl_doc.get("items") or []):
                if isinstance(item, dict) and item.get("code"):
                    _add(item["code"], require_etf_prefix=True)

        # 3. real_positions.json
        rp_doc = _read_json_optional(paths.PANEL_DIR / "real_positions.json")
        if isinstance(rp_doc, dict):
            for row in (rp_doc.get("positions") or []):
                if isinstance(row, dict) and row.get("code"):
                    _add(row["code"], require_etf_prefix=True)

        # 4. 兜底：etf_snapshot_latest 缺失时走 eltdx codes.etfs
        if not glbs:
            qmod = _quotes_mod()
            for mkt in ("sh", "sz"):
                rows = qmod.call("codes.etfs", mkt) or ()
                for row in rows:
                    fc = getattr(row, "full_code", None) or (
                        f"{mkt}{getattr(row, 'code', '')}" if getattr(row, "code", None) else row
                    )
                    _add(fc, require_etf_prefix=True)

        with self._lock:
            self._etf_universe_date = today8
            self._etf_universe = list(glbs)
        return glbs

    def _fetch_snapshots_batched(
        self,
        glbs: Sequence[str],
        *,
        asof_str: str,
        phase: str,
        source: str,
    ) -> list[tuple[str, dict[str, Any], float | None]]:
        qmod = _quotes_mod()
        out: list[tuple[str, dict[str, Any], float | None]] = []
        seen: set[str] = set()
        for i in range(0, len(glbs), SNAP_BATCH_SIZE):
            batch = list(glbs[i:i + SNAP_BATCH_SIZE])
            if not batch:
                continue
            res = qmod.call("quotes.get_snapshots", batch, on_missing="skip")
            for rec in _extract_records(res):
                parsed = _parse_eltdx_record(rec, asof_str=asof_str, phase=phase, source=source)
                if parsed is None:
                    continue
                ts_code = parsed[0]
                if ts_code in seen:
                    continue
                seen.add(ts_code)
                out.append(parsed)
        return out

    def _fetch_etfs(
        self,
        today8: str,
        asof_str: str,
        phase: str,
    ) -> list[tuple[str, dict[str, Any], float | None]]:
        glbs = self._build_etf_universe(today8)
        if not glbs:
            return []
        return self._fetch_snapshots_batched(
            glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub"
        )

    def _fetch_indices(
        self,
        asof_str: str,
        phase: str,
    ) -> list[tuple[str, dict[str, Any], float | None]]:
        return self._fetch_snapshots_batched(
            CORE_INDICES, asof_str=asof_str, phase=phase, source="eltdx:live_hub"
        )

    def _fetch_adhoc_missing(
        self,
        missing_ts: Sequence[str],
        cur: _dt.datetime,
        *,
        wait_s: float,
    ) -> None:
        phase = trade_clock.market_phase(cur)
        if phase in ("pre_open", "non_trading"):
            return
        today8 = cur.strftime("%Y%m%d")
        now_mono = time.monotonic()
        freeze_now = self._is_close_freeze_window(cur)

        with self._lock:
            st = self._groups["adhoc"]
            if st.last_fail_mono > 0 and (now_mono - st.last_fail_mono) < FAIL_BACKOFF_S:
                return
            glbs: list[str] = []
            picked_ts: list[str] = []
            for ts in missing_ts:
                last_seen = self._adhoc_seen.get(ts, 0.0)
                if freeze_now and last_seen < 0:
                    continue  # 盘后定格已尝试过该码
                if not freeze_now and last_seen > 0 and (now_mono - last_seen) < ADHOC_TTL_S:
                    continue
                g = _normalize_glb(ts)
                if g:
                    glbs.append(g)
                    picked_ts.append(ts)
            if not glbs:
                return
            if st.inflight:
                ev = st.inflight_event
                is_leader = False
            else:
                ev = threading.Event()
                st.inflight = True
                st.inflight_event = ev
                is_leader = True

        if not is_leader:
            if wait_s > 0 and ev is not None:
                ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))
            return

        def _worker() -> None:
            asof_str = cur.strftime("%Y-%m-%d %H:%M:%S")
            updated = 0
            err_msg: str | None = None
            try:
                parsed = self._fetch_snapshots_batched(
                    glbs, asof_str=asof_str, phase=phase, source="eltdx:live_hub"
                )
                if parsed:
                    updated = self._commit_records(
                        group="adhoc",
                        today8=today8,
                        cur=cur,
                        asof_str=asof_str,
                        parsed=parsed,
                        freeze_close=freeze_now,
                    )
                if updated > 0:
                    ok_mono = time.monotonic()
                    with self._lock:
                        st_inner = self._groups["adhoc"]
                        for ts in picked_ts:
                            self._adhoc_seen[ts] = -1.0 if freeze_now else ok_mono
                        st_inner.last_ok_mono = ok_mono
                        st_inner.last_ok_at = asof_str
                        st_inner.sweep_count += 1
                        st_inner.last_error = None
                    self._persist_disk_if_due(cur, force_quotes=freeze_now)
            except Exception as exc:  # noqa: BLE001
                err_msg = f"{type(exc).__name__}: {exc}"
                logger.warning("LiveQuoteHub adhoc 补采失败: %s", err_msg)
            finally:
                done_mono = time.monotonic()
                with self._lock:
                    st_inner = self._groups["adhoc"]
                    if updated == 0:
                        for ts in picked_ts:
                            self._adhoc_seen[ts] = -1.0 if freeze_now else done_mono
                        if err_msg:
                            st_inner.last_fail_mono = done_mono
                            st_inner.error_count += 1
                            st_inner.last_error = err_msg
                    st_inner.inflight = False
                    if st_inner.inflight_event is ev:
                        st_inner.inflight_event = None
                    if ev is not None:
                        ev.set()

        th = threading.Thread(target=_worker, name="panel-v2-lq-adhoc", daemon=True)
        th.start()
        if wait_s > 0 and ev is not None:
            ev.wait(timeout=min(float(wait_s), MAX_WAIT_S))

    # ------------------------------------------------------------ 原子合并 + 5 分钟涨速

    def _commit_records(
        self,
        *,
        group: str,
        today8: str,
        cur: _dt.datetime,
        asof_str: str,
        parsed: Sequence[tuple[str, dict[str, Any], float | None]],
        freeze_close: bool,
    ) -> int:
        t_now = trade_clock.session_elapsed_seconds(cur)
        with self._lock:
            if self._trade_date != today8:
                self._ensure_day_locked(today8, cur)

            ring_key = group if group in self._rings else None
            ring_snapshot = list(self._rings[ring_key]) if ring_key else []
            new_frame: dict[str, float] = {}
            count = 0

            for ts_code, rec, tdx_speed in parsed:
                px = rec.get("price")
                prev_rec = self._quotes.get(ts_code)
                if ring_key is not None and px is not None and float(px) > 0 and ts_code not in BREADTH_PSEUDO_CODES:
                    new_frame[ts_code] = float(px)

                # 计算 pct_5m（广度伪指数不算涨速）
                if ts_code in BREADTH_PSEUDO_CODES:
                    rec["pct_5m"] = None
                    rec["pct_5m_source"] = None
                else:
                    use_ring = ring_snapshot
                    if ring_key is None:
                        fallback_key = "etfs" if _is_etf_ts(ts_code) else (
                            "indices" if ts_code in CORE_INDICES_TS else "ashares"
                        )
                        use_ring = list(self._rings[fallback_key])
                    p5, p5_src = _compute_pct_5m_from_ring(use_ring, t_now, ts_code, px, tdx_speed)
                    # 若本次没算出（例如收盘后单次重启且内存已有之前定格的 pct_5m），保留已有值
                    if p5 is None and prev_rec is not None and prev_rec.get("pct_5m") is not None:
                        rec["pct_5m"] = prev_rec.get("pct_5m")
                        rec["pct_5m_source"] = prev_rec.get("pct_5m_source")
                    else:
                        rec["pct_5m"] = p5
                        rec["pct_5m_source"] = p5_src

                self._quotes[ts_code] = rec
                if group != "adhoc":
                    self._code_group[ts_code] = group
                elif ts_code not in self._code_group:
                    self._code_group[ts_code] = (
                        "indices" if ts_code in CORE_INDICES_TS else ("etfs" if _is_etf_ts(ts_code) else "adhoc")
                    )
                count += 1

            if ring_key is not None and new_frame:
                ring = self._rings[ring_key]
                if ring and abs(t_now - ring[-1][0]) < 5.0:
                    ring[-1] = (t_now, new_frame)
                else:
                    ring.append((t_now, new_frame))

            if count > 0:
                self._asof = asof_str
                self._source_tag = "live_quotes"
            return count

    # ------------------------------------------------------------ 公开读接口

    def _read_disk_for_date(self, date8: str, phase: str, codes: Iterable[str] | None, include_etf: bool) -> dict[str, Any]:
        doc = _read_json_optional(self._quotes_file(date8))
        if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != date8:
            return {
                "trade_date": None,
                "asof": None,
                "phase": phase,
                "frozen_close": False,
                "source": "live_quotes:empty",
                "count": 0,
                "quotes": {},
            }
        raw_quotes = doc.get("quotes") if isinstance(doc.get("quotes"), dict) else {}
        want: set[str] | None = None
        if codes is not None:
            want = {ts for ts in (_to_ts_code(c) for c in codes) if ts}
        out_q: dict[str, dict[str, Any]] = {}
        for raw_code, row in raw_quotes.items():
            ts_code = _to_ts_code(raw_code)
            if not ts_code:
                continue
            if want is not None and ts_code not in want:
                continue
            unpacked = _unpack_quote_row(ts_code, row)
            if unpacked is None:
                continue
            rec, grp = unpacked
            if want is None and not include_etf and grp == "etfs":
                continue
            out_q[ts_code] = rec
        fc_raw = doc.get("frozen_close")
        frozen = bool(all(fc_raw.values())) if isinstance(fc_raw, dict) and fc_raw else bool(fc_raw)
        return {
            "trade_date": date8,
            "asof": doc.get("asof"),
            "phase": phase,
            "frozen_close": frozen,
            "source": "live_quotes:disk",
            "count": len(out_q),
            "quotes": out_q,
        }

    def live_snapshot(
        self,
        codes: Iterable[str] | None = None,
        *,
        include_etf: bool = False,
        allow_fetch: bool = True,
        wait_s: float = 0.0,
        now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, Any]:
        """统一实时行情快照（默认非阻塞 `<1ms`；盘前/休市 0 RPC；回放态断流改走 sim.quotes）。"""
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            sim_ctx = _sc.get_sim_context()
            from app.core.contract import get_hook  # noqa: PLC0415

            hook = get_hook("sim.quotes")
            if callable(hook):
                res = hook(
                    "live_snapshot",
                    sim_ctx,
                    codes,
                    include_etf=include_etf,
                    for_date=for_date,
                )
                if isinstance(res, dict) and isinstance(res.get("quotes"), dict):
                    return res
            cur_sim = now or _sc.effective_now(sim_ctx)
            return {
                "trade_date": sim_ctx.as_of_date or cur_sim.strftime("%Y%m%d"),
                "asof": cur_sim.strftime("%Y-%m-%d %H:%M:%S"),
                "phase": trade_clock.market_phase(cur_sim),
                "frozen_close": False,
                "source": "sim:empty",
                "count": 0,
                "quotes": {},
            }

        cur = now or _dt.datetime.now()
        phase = trade_clock.market_phase(cur)

        # 盘前 / 非交易日：绝不扫 eltdx；仅显式指定 for_date 时读历史收盘缓存
        if phase in ("pre_open", "non_trading"):
            req_d8 = trade_clock.normalize_date8(for_date) if for_date else None
            if req_d8:
                return self._read_disk_for_date(req_d8, phase, codes, include_etf)
            return {
                "trade_date": None,
                "asof": None,
                "phase": phase,
                "frozen_close": False,
                "source": "live_quotes:empty",
                "count": 0,
                "quotes": {},
            }

        today8 = cur.strftime("%Y%m%d")
        req_d8 = trade_clock.normalize_date8(for_date) if for_date else None
        if req_d8 and req_d8 != today8:
            return self._read_disk_for_date(req_d8, phase, codes, include_etf)

        with self._lock:
            self._ensure_day_locked(today8, cur)

        now_mono = time.monotonic()
        want_list: list[str] | None = None
        if codes is not None:
            if isinstance(codes, str):
                codes = [codes]
            want_list = []
            seen_want: set[str] = set()
            for raw in codes:
                ts = _to_ts_code(raw)
                if ts and ts not in seen_want:
                    seen_want.add(ts)
                    want_list.append(ts)

        if allow_fetch:
            freeze_now = self._is_close_freeze_window(cur)
            if want_list is None:
                with self._lock:
                    has_ashares = self._groups["ashares"].sweep_count > 0 or (
                        self._source_tag == "live_quotes:disk"
                        and any(g == "ashares" for g in self._code_group.values())
                    )
                    has_etfs = self._groups["etfs"].sweep_count > 0 or (
                        self._source_tag == "live_quotes:disk"
                        and any(g == "etfs" for g in self._code_group.values())
                    )
                    has_indices = self._groups["indices"].sweep_count > 0 or (
                        self._source_tag == "live_quotes:disk"
                        and any(g == "indices" for g in self._code_group.values())
                    )
                wait_events: list[threading.Event] = []
                ev_a = self._trigger_group_sweep("ashares", cur, wait_s=0.0)
                if wait_s > 0 and not has_ashares and ev_a is not None:
                    wait_events.append(ev_a)
                ev_i = self._trigger_group_sweep("indices", cur, wait_s=0.0)
                if wait_s > 0 and not has_indices and ev_i is not None:
                    wait_events.append(ev_i)
                if include_etf:
                    ev_e = self._trigger_group_sweep("etfs", cur, wait_s=0.0)
                    if wait_s > 0 and not has_etfs and ev_e is not None:
                        wait_events.append(ev_e)
                if wait_events:
                    deadline = time.monotonic() + min(float(wait_s), MAX_WAIT_S)
                    for ev in wait_events:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            break
                        ev.wait(timeout=rem)
            elif want_list:
                with self._lock:
                    missing = [ts for ts in want_list if ts not in self._quotes]
                    stale_adhoc = [
                        ts
                        for ts in want_list
                        if ts in self._quotes
                        and self._code_group.get(ts) == "adhoc"
                        and (
                            (freeze_now and self._adhoc_seen.get(ts, 0.0) >= 0)
                            or (
                                not freeze_now
                                and trade_clock.in_continuous_session(cur)
                                and (now_mono - self._adhoc_seen.get(ts, 0.0)) >= ADHOC_TTL_S
                            )
                        )
                    ]
                if all(ts in CORE_INDICES_TS for ts in want_list):
                    self._trigger_group_sweep(
                        "indices", cur, wait_s=(wait_s if missing else 0.0)
                    )
                elif missing:
                    if len(missing) > SNAP_BATCH_SIZE * 2:
                        need_etf = any(_is_etf_ts(ts) for ts in missing)
                        need_stock = any(
                            not _is_etf_ts(ts) and ts not in CORE_INDICES_TS for ts in missing
                        )
                        wait_events_m: list[threading.Event] = []
                        if need_stock:
                            ev_s = self._trigger_group_sweep("ashares", cur, wait_s=0.0)
                            if wait_s > 0 and ev_s is not None:
                                wait_events_m.append(ev_s)
                        if need_etf:
                            ev_e = self._trigger_group_sweep("etfs", cur, wait_s=0.0)
                            if wait_s > 0 and ev_e is not None:
                                wait_events_m.append(ev_e)
                        if wait_events_m:
                            deadline = time.monotonic() + min(float(wait_s), MAX_WAIT_S)
                            for ev in wait_events_m:
                                rem = deadline - time.monotonic()
                                if rem <= 0:
                                    break
                                ev.wait(timeout=rem)
                    else:
                        self._fetch_adhoc_missing(missing, cur, wait_s=wait_s)
                else:
                    # 全量命中内存：后台静默检查归属组是否到期（不阻塞调用方）
                    groups_touched = {
                        self._code_group.get(ts, "ashares") for ts in want_list
                    }
                    for g in ("indices", "ashares", "etfs"):
                        if g in groups_touched:
                            self._trigger_group_sweep(g, cur, wait_s=0.0)
                    if stale_adhoc:
                        self._fetch_adhoc_missing(stale_adhoc, cur, wait_s=0.0)

        with self._lock:
            out_q: dict[str, dict[str, Any]] = {}
            if want_list is not None:
                for ts in want_list:
                    rec = self._quotes.get(ts)
                    if rec is not None:
                        out_q[ts] = dict(rec)
                if not want_list:
                    frozen = False
                elif all(ts in CORE_INDICES_TS for ts in want_list):
                    frozen = self._groups["indices"].frozen_close
                elif all(_is_etf_ts(ts) for ts in want_list):
                    frozen = self._groups["etfs"].frozen_close or all(
                        self._adhoc_seen.get(ts, 0.0) < 0 for ts in want_list
                    )
                else:
                    def _is_code_frozen(ts: str) -> bool:
                        grp = self._code_group.get(ts)
                        if grp in ("ashares", "etfs", "indices"):
                            return self._groups[grp].frozen_close
                        return self._adhoc_seen.get(ts, 0.0) < 0

                    frozen = bool(out_q) and all(_is_code_frozen(ts) for ts in want_list)
            else:
                for ts, rec in self._quotes.items():
                    if not include_etf and self._code_group.get(ts) == "etfs":
                        continue
                    out_q[ts] = dict(rec)
                frozen = self._groups["ashares"].frozen_close and (
                    not include_etf or self._groups["etfs"].frozen_close
                )

            src = self._source_tag if out_q else "live_quotes:empty"
            return {
                "trade_date": self._trade_date if out_q else today8,
                "asof": self._asof,
                "phase": phase,
                "frozen_close": bool(frozen),
                "source": src,
                "count": len(out_q),
                "quotes": out_q,
            }

    def live_quotes_map(
        self,
        codes: Iterable[str] | None = None,
        *,
        include_etf: bool = False,
        allow_fetch: bool = True,
        wait_s: float = 0.0,
        now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        return self.live_snapshot(
            codes,
            include_etf=include_etf,
            allow_fetch=allow_fetch,
            wait_s=wait_s,
            now=now,
            for_date=for_date,
        )["quotes"]

    def live_quote(
        self,
        code: str,
        *,
        allow_fetch: bool = True,
        wait_s: float = 0.0,
        now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, Any] | None:
        ts = _to_ts_code(code)
        if not ts:
            return None
        qmap = self.live_quotes_map(
            [ts],
            include_etf=True,
            allow_fetch=allow_fetch,
            wait_s=wait_s,
            now=now,
            for_date=for_date,
        )
        return qmap.get(ts)

    def live_indices(
        self,
        *,
        allow_fetch: bool = True,
        wait_s: float = 0.0,
        now: _dt.datetime | None = None,
        for_date: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        qmap = self.live_quotes_map(
            list(CORE_INDICES_TS),
            include_etf=False,
            allow_fetch=allow_fetch,
            wait_s=wait_s,
            now=now,
            for_date=for_date,
        )
        out: dict[str, dict[str, Any]] = {}
        for ts, rec in qmap.items():
            item = dict(rec)
            item["last"] = item.get("price")
            out[ts] = item
        return out

    def status(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        from app.core import sim_clock as _sc  # noqa: PLC0415

        if _sc.is_replay():
            sim_ctx = _sc.get_sim_context()
            cur_sim = now or _sc.effective_now(sim_ctx)
            return {
                "running": False,
                "trade_date": sim_ctx.as_of_date or cur_sim.strftime("%Y%m%d"),
                "asof": cur_sim.strftime("%Y-%m-%d %H:%M:%S"),
                "source": "sim:replay",
                "phase": trade_clock.market_phase(cur_sim),
                "in_continuous_session": trade_clock.in_continuous_session(cur_sim),
                "frozen_close": {"ashares": False, "etfs": False, "indices": False},
                "all_frozen": False,
                "counts": {"total": 0, "ashares": 0, "etfs": 0, "indices": 0, "adhoc": 0},
                "ring_depth": {"ashares": 0, "etfs": 0, "indices": 0},
                "groups": {},
                "disk": {
                    "dir": str(_cache_dir()),
                    "quotes_file": None,
                    "quotes_exists": False,
                    "last_save_at": None,
                    "last_ring_save_at": None,
                },
            }
        cur = now or _dt.datetime.now()
        now_mono = time.monotonic()
        with self._lock:
            counts: dict[str, int] = {"total": len(self._quotes)}
            for grp in ("ashares", "etfs", "indices", "adhoc"):
                counts[grp] = 0
            for grp in self._code_group.values():
                counts[grp] = counts.get(grp, 0) + 1
            groups_info: dict[str, Any] = {}
            for name, st in self._groups.items():
                age = round(max(0.0, now_mono - st.last_ok_mono), 1) if st.last_ok_mono > 0 else None
                groups_info[name] = {
                    "sweeps": st.sweep_count,
                    "errors": st.error_count,
                    "last_ok_at": st.last_ok_at,
                    "last_ok_age_s": age,
                    "last_error": st.last_error,
                    "inflight": st.inflight,
                    "frozen_close": st.frozen_close,
                    "min_interval_s": st.min_interval_s,
                }
            frozen_map = {k: self._groups[k].frozen_close for k in ("ashares", "etfs", "indices")}
            ring_depth = {k: len(v) for k, v in self._rings.items()}
            td = self._trade_date
            qpath = self._quotes_file(td) if td else None
            return {
                "running": bool(self._started and self._thread is not None and self._thread.is_alive()),
                "trade_date": td,
                "asof": self._asof,
                "source": self._source_tag,
                "phase": trade_clock.market_phase(cur),
                "in_continuous_session": trade_clock.in_continuous_session(cur),
                "frozen_close": frozen_map,
                "all_frozen": all(frozen_map.values()),
                "counts": counts,
                "ring_depth": ring_depth,
                "groups": groups_info,
                "disk": {
                    "dir": str(_cache_dir()),
                    "quotes_file": str(qpath) if qpath else None,
                    "quotes_exists": bool(qpath and qpath.is_file()),
                    "last_save_at": self._last_disk_save_at,
                    "last_ring_save_at": self._last_ring_save_at,
                },
            }


# ---------------------------------------------------------------- 进程单例与门面函数

_HUB_LOCK = threading.Lock()
_HUB: LiveQuoteHub | None = None


def get_hub() -> LiveQuoteHub:
    global _HUB
    with _HUB_LOCK:
        if _HUB is None:
            _HUB = LiveQuoteHub()
        return _HUB


def start_hub() -> LiveQuoteHub:
    hub = get_hub()
    hub.start()
    return hub


def stop_hub() -> None:
    with _HUB_LOCK:
        hub = _HUB
    if hub is not None:
        hub.stop()


def live_snapshot(
    codes: Iterable[str] | None = None,
    *,
    include_etf: bool = False,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: _dt.datetime | None = None,
    for_date: str | None = None,
) -> dict[str, Any]:
    return get_hub().live_snapshot(
        codes,
        include_etf=include_etf,
        allow_fetch=allow_fetch,
        wait_s=wait_s,
        now=now,
        for_date=for_date,
    )


def live_quotes_map(
    codes: Iterable[str] | None = None,
    *,
    include_etf: bool = False,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: _dt.datetime | None = None,
    for_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    return get_hub().live_quotes_map(
        codes,
        include_etf=include_etf,
        allow_fetch=allow_fetch,
        wait_s=wait_s,
        now=now,
        for_date=for_date,
    )


def live_quote(
    code: str,
    *,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: _dt.datetime | None = None,
    for_date: str | None = None,
) -> dict[str, Any] | None:
    return get_hub().live_quote(
        code,
        allow_fetch=allow_fetch,
        wait_s=wait_s,
        now=now,
        for_date=for_date,
    )


def live_indices(
    *,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: _dt.datetime | None = None,
    for_date: str | None = None,
) -> dict[str, dict[str, Any]]:
    return get_hub().live_indices(
        allow_fetch=allow_fetch,
        wait_s=wait_s,
        now=now,
        for_date=for_date,
    )


def live_status(now: _dt.datetime | None = None) -> dict[str, Any]:
    return get_hub().status(now=now)


def live_reset() -> None:
    """测试隔离用：停掉后台线程并重置单例（不触碰磁盘）。"""
    global _HUB
    with _HUB_LOCK:
        hub = _HUB
        _HUB = None
    if hub is not None:
        try:
            hub.stop()
        except Exception:  # noqa: BLE001
            pass
