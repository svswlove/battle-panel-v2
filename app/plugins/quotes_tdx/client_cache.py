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
_XDXR_DIVIDEND_CATEGORY = 1
_INDEX_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (("SH", ("000",)), ("SZ", ("399",)))
_INDEX_BARE_PREFIX: tuple[str, ...] = ("880", "881")


def normalize(code: str) -> str | None:
    """`600519.SH` / `sh600519` / `600519` → `sh600519`；无法识别返回 None。"""
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        return low
    body, _, suffix = raw.partition(".")
    body = body.strip()
    if len(body) != 6 or not body.isdigit():
        return None
    sfx = suffix.upper()
    if suffix and sfx not in ("SH", "SZ", "BJ"):
        return None
    if sfx:
        return sfx.lower() + body
    if body.startswith("920") or body[0] in "48":
        return "bj" + body
    if body[0] in "659":
        return "sh" + body
    if body[0] in "013":
        return "sz" + body
    return None


def to_ts_code(code: str) -> str | None:
    """反向：`sh600519` → `600519.SH`。"""
    g = normalize(code)
    if not g:
        return None
    return g[2:] + "." + {"sh": "SH", "sz": "SZ", "bj": "BJ"}[g[:2]]


class _Cache:
    """极简 TTL 缓存：键 → (时间戳, 值)。按标的数量上限淘汰最旧的，支持 singleflight。"""

    def __init__(self, keep: int = 16) -> None:
        self._d: dict[str, tuple[float, Any]] = {}
        self._keep = keep
        self._lock = threading.Lock()
        self._inflight: dict[str, threading.Event] = {}
        self._flight_res: dict[threading.Event, list[Any]] = {}

    def _put_locked(self, key: str, value: Any) -> None:
        self._d[key] = (time.monotonic(), value)
        if len(self._d) > self._keep:
            oldest = min(self._d, key=lambda k: self._d[k][0])
            self._d.pop(oldest, None)

    def get(self, key: str, ttl: float) -> Any:
        with self._lock:
            hit = self._d.get(key)
            if hit and (time.monotonic() - hit[0]) < ttl:
                return hit[1]
            return None

    def put(self, key: str, value: Any) -> None:
        with self._lock:
            self._put_locked(key, value)

    def get_or_load(
        self,
        key: str,
        ttl: float,
        loader: Callable[[], Any],
        *,
        cache_none: bool = False,
    ) -> Any:
        while True:
            with self._lock:
                hit = self._d.get(key)
                if hit is not None and (time.monotonic() - hit[0]) < ttl:
                    if hit[1] is not None or cache_none:
                        return hit[1]
                ev = self._inflight.get(key)
                if ev is None:
                    ev = threading.Event()
                    res_box: list[Any] = []
                    self._inflight[key] = ev
                    self._flight_res[ev] = res_box
                    is_leader = True
                else:
                    res_box = self._flight_res[ev]
                    is_leader = False
            if not is_leader:
                ev.wait()
                if res_box:
                    return res_box[0]
                continue
            try:
                val = loader()
            except BaseException:
                with self._lock:
                    if self._inflight.get(key) is ev:
                        self._inflight.pop(key, None)
                    self._flight_res.pop(ev, None)
                    ev.set()
                raise
            with self._lock:
                if val is not None or cache_none:
                    self._put_locked(key, val)
                res_box.append(val)
                if self._inflight.get(key) is ev:
                    self._inflight.pop(key, None)
                self._flight_res.pop(ev, None)
                ev.set()
            return val

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


def _tdx_market(ts_code: str) -> int | None:
    c = str(ts_code or "").split(".")[0]
    if c.startswith("920"):
        return None
    if c.startswith(("60", "68", "9", "5")):
        return 1
    if c.startswith(("00", "30", "12", "15", "16", "18", "20", "39")):
        return 0
    return None


def _is_index(ts_code: str) -> bool:
    raw = str(ts_code or "").strip()
    body, _, suffix = raw.partition(".")
    body, sfx = body.strip(), suffix.strip().upper()
    if len(body) != 6 or not body.isdigit():
        return False
    for market, prefixes in _INDEX_RULES:
        if sfx == market:
            return any(body.startswith(p) for p in prefixes)
    if not sfx:
        return body.startswith(_INDEX_BARE_PREFIX)
    return False


def _xdxr_event(rec: Any) -> dict[str, Any] | None:
    try:
        y, m, d = (
            int(getattr(rec, "date_raw")) // 10000,
            int(getattr(rec, "date_raw")) // 100 % 100,
            int(getattr(rec, "date_raw")) % 100,
        )
    except (TypeError, ValueError):
        date = getattr(rec, "date", None)
        if not hasattr(date, "strftime"):
            return None
        y, m, d = date.year, date.month, date.day
    if not (1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 31):
        return None
    cat = getattr(rec, "category_raw", None)
    out: dict[str, Any] = {
        "date": "%04d%02d%02d" % (y, m, d),
        "category": cat,
        "type": XDXR_CATEGORY.get(cat, str(cat)),
        "fenhong": None,
        "songzhuangu": None,
        "peigu": None,
        "peigujia": None,
    }
    if cat == _XDXR_DIVIDEND_CATEGORY:
        out.update({
            "fenhong": getattr(rec, "c1_float", None),
            "songzhuangu": getattr(rec, "c3_float", None),
            "peigu": getattr(rec, "c4_float", None),
            "peigujia": getattr(rec, "c2_float", None),
        })
    return out
