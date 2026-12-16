# -*- coding: utf-8 -*-
"""eltdx 客户端 TTL 单飞缓存、代码归一与 XDXR 纯解析辅助（quotes_tdx）。"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from app.shared.codes import suffix_of

def normalize(code: str) -> str | None:
    if not (raw := str(code or "").strip()):
        return None
    if (low := raw.lower())[:2] in ("sh", "sz", "bj") and len(low) == 8 and low[2:].isascii() and low[2:].isdigit():
        return low
    body, _, suffix = raw.partition(".")
    body, sfx = body.strip(), suffix.upper()
    if len(body) != 6 or not body.isdigit() or (suffix and sfx not in ("SH", "SZ", "BJ")):
        return None
    return (sfx or s).lower() + body if (sfx or (s := suffix_of(body))) else None

to_ts_code = lambda code: f"{g[2:]}.{g[:2].upper()}" if (g := normalize(code)) else None  # noqa: E731

XDXR_CATEGORY: dict[int, str] = {
    1: "除权除息", 2: "送配股上市", 3: "非流通股上市", 4: "未知", 5: "股本变化",
    6: "增发新股", 7: "股份回购", 8: "增发新股上市", 9: "转配股上市",
    10: "可转债上市", 11: "扩缩股", 12: "非流通股缩股", 13: "送认购权证", 14: "送认沽权证",
}
_INDEX_RULES = (("SH", ("000",)), ("SZ", ("399",)))


class _Cache:
    """极简 TTL 缓存：键 → (时间戳, 值)，支持数量淘汰与 singleflight。"""

    def __init__(self, keep: int = 16) -> None:
        self._d: dict[str, tuple[float, Any]] = {}
        self._keep, self._lock, self._inflight, self._flight_res = keep, threading.Lock(), {}, {}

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
                if (ev := self._inflight.get(key)) is None:
                    ev, res_box, is_leader = threading.Event(), [], True
                    self._inflight[key], self._flight_res[ev] = ev, res_box
                else:
                    res_box, is_leader = self._flight_res[ev], False
            if not is_leader:
                ev.wait()
                if res_box:
                    return res_box[0]
                continue
            ok, val = False, None
            try:
                val, ok = loader(), True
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
    return None if c.startswith("920") else (1 if c.startswith(("60", "68", "9", "5")) else (0 if c.startswith(("00", "30", "12", "15", "16", "18", "20", "39")) else None))

def _is_index(ts_code: str) -> bool:
    body, _, suffix = str(ts_code or "").strip().partition(".")
    body, sfx = body.strip(), suffix.strip().upper()
    if len(body) != 6 or not body.isdigit():
        return False
    return any(sfx == m and body.startswith(p) for m, p in _INDEX_RULES) or ((not sfx) and body.startswith(("880", "881")))

def _xdxr_event(rec: Any) -> dict[str, Any] | None:
    try:
        dr = int(getattr(rec, "date_raw"))
        y, m, d = dr // 10000, dr // 100 % 100, dr % 100
    except (TypeError, ValueError):
        if not hasattr(dt := getattr(rec, "date", None), "strftime"):
            return None
        y, m, d = dt.year, dt.month, dt.day
    if not (1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    cat = getattr(rec, "category_raw", None)
    return {"date": f"{y:04d}{m:02d}{d:02d}", "category": cat, "type": XDXR_CATEGORY.get(cat, str(cat)), **{k: (getattr(rec, a, None) if cat == 1 else None) for k, a in (("fenhong", "c1_float"), ("songzhuangu", "c3_float"), ("peigu", "c4_float"), ("peigujia", "c2_float"))}}
