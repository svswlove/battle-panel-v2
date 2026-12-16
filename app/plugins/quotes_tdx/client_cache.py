# -*- coding: utf-8 -*-
"""eltdx 客户端 TTL 单飞缓存、代码归一与 XDXR 纯解析辅助（quotes_tdx）。"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

XDXR_CATEGORY: dict[int, str] = {
    1: "除权除息", 2: "送配股上市", 3: "非流通股上市", 4: "未知", 5: "股本变化",
    6: "增发新股", 7: "股份回购", 8: "增发新股上市", 9: "转配股上市",
    10: "可转债上市", 11: "扩缩股", 12: "非流通股缩股", 13: "送认购权证", 14: "送认沽权证",
}
_INDEX_RULES = (("SH", ("000",)), ("SZ", ("399",)))


def normalize(code: str) -> str | None:
    """`600519.SH` / `sh600519` / `600519` → `sh600519`；无法识别返回 None。"""
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        return low
    body, _, suffix = raw.partition(".")
    body, sfx = body.strip(), suffix.upper()
    if len(body) != 6 or not body.isdigit() or (suffix and sfx not in ("SH", "SZ", "BJ")):
        return None
    if sfx:
        return sfx.lower() + body
    if body.startswith("920") or body[0] in "48":
        return "bj" + body
    return ("sh" + body) if body[0] in "659" else (("sz" + body) if body[0] in "013" else None)


def to_ts_code(code: str) -> str | None:
    """反向：`sh600519` → `600519.SH`。"""
    g = normalize(code)
    return f"{g[2:]}.{g[:2].upper()}" if g else None


class _Cache:
    """极简 TTL 缓存：键 → (时间戳, 值)，支持数量淘汰与 singleflight。"""

    def __init__(self, keep: int = 16) -> None:
        self._d: dict[str, tuple[float, Any]] = {}
        self._keep = keep
        self._lock = threading.Lock()
        self._inflight: dict[str, threading.Event] = {}
        self._flight_res: dict[threading.Event, list[Any]] = {}

    def _put_locked(self, key: str, value: Any) -> None:
        self._d[key] = (time.monotonic(), value)
        if len(self._d) > self._keep:
            self._d.pop(min(self._d, key=lambda k: self._d[k][0]), None)

    def get(self, key: str, ttl: float) -> Any:
        with self._lock:
            hit = self._d.get(key)
            return hit[1] if (hit and (time.monotonic() - hit[0]) < ttl) else None

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._put_locked(key, value)

    def get_or_load(self, key: str, ttl: float, loader: Callable[[], Any], *, cache_none: bool = False) -> Any:
        while True:
            with self._lock:
                hit = self._d.get(key)
                if hit is not None and (time.monotonic() - hit[0]) < ttl and (hit[1] is not None or cache_none):
                    return hit[1]
                ev = self._inflight.get(key)
                if ev is None:
                    ev = threading.Event()
                    res_box: list[Any] = []
                    self._inflight[key], self._flight_res[ev], is_leader = ev, res_box, True
                else:
                    res_box, is_leader = self._flight_res[ev], False
            if not is_leader:
                ev.wait()
                if res_box:
                    return res_box[0]
                continue
            ok, val = False, None
            try:
                val = loader()
                ok = True
                return val
            finally:
                with self._lock:
                    if ok:
                        if val is not None or cache_none:
                            self._put_locked(key, val)
                        res_box.append(val)
                    if self._inflight.get(key) is ev:
                        self._inflight.pop(key, None)
                    self._flight_res.pop(ev, None)
                    ev.set()

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


def _tdx_market(ts_code: str) -> int | None:
    c = str(ts_code or "").split(".")[0]
    if c.startswith("920"):
        return None
    if c.startswith(("60", "68", "9", "5")):
        return 1
    return 0 if c.startswith(("00", "30", "12", "15", "16", "18", "20", "39")) else None


def _is_index(ts_code: str) -> bool:
    body, _, suffix = str(ts_code or "").strip().partition(".")
    body, sfx = body.strip(), suffix.strip().upper()
    if len(body) != 6 or not body.isdigit():
        return False
    for market, prefixes in _INDEX_RULES:
        if sfx == market:
            return body.startswith(prefixes)
    return (not sfx) and body.startswith(("880", "881"))


def _xdxr_event(rec: Any) -> dict[str, Any] | None:
    try:
        dr = int(getattr(rec, "date_raw"))
        y, m, d = dr // 10000, dr // 100 % 100, dr % 100
    except (TypeError, ValueError):
        dt = getattr(rec, "date", None)
        if not hasattr(dt, "strftime"):
            return None
        y, m, d = dt.year, dt.month, dt.day
    if not (1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    cat = getattr(rec, "category_raw", None)
    is_div = cat == 1
    return {
        "date": f"{y:04d}{m:02d}{d:02d}",
        "category": cat,
        "type": XDXR_CATEGORY.get(cat, str(cat)),
        "fenhong": getattr(rec, "c1_float", None) if is_div else None,
        "songzhuangu": getattr(rec, "c3_float", None) if is_div else None,
        "peigu": getattr(rec, "c4_float", None) if is_div else None,
        "peigujia": getattr(rec, "c2_float", None) if is_div else None,
    }
