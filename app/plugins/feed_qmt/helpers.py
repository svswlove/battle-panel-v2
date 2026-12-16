# -*- coding: utf-8 -*-
"""feed_qmt 辅助纯函数与常量（零连接、零线程、零 core 业务导入）。"""
from __future__ import annotations

import queue
import time
from datetime import datetime, time as _dtime
from typing import Any

QUEUE_MAXSIZE = 20000
TICK_MAX_AGE_S = 300.0
OVERLAY_WINDOW_S = 5.0
FRESH_WINDOW_S = 120
SUPERVISOR_INTERVAL_S = 1.0
OFFSESSION_SUPERVISOR_S = 30.0
OFFSESSION_POLL_S = 60.0
CONSUME_IDLE_TIMEOUT_S = 5.0
INTEREST_INTERVAL_S = 15.0
MAX_LEVELS = 5


def to_ts_code_pure(code: str) -> str | None:
    """纯函数：`sh600519` / `600519.SH` / `600519` → `600519.SH`。"""
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        prefix, body = low[:2], low[2:]
        return body + "." + {"sh": "SH", "sz": "SZ", "bj": "BJ"}[prefix]
    body, _, suffix = raw.partition(".")
    body = body.strip()
    if len(body) != 6 or not body.isdigit():
        return None
    sfx = suffix.upper()
    if suffix and sfx not in ("SH", "SZ", "BJ"):
        return None
    if sfx:
        return f"{body}.{sfx}"
    if body.startswith("920") or body[0] in "48":
        return f"{body}.BJ"
    if body[0] in "659":
        return f"{body}.SH"
    if body[0] in "013":
        return f"{body}.SZ"
    return None


def _is_trading_day_safe(n: datetime, trade_clock: Any = None) -> bool:
    if trade_clock is not None:
        try:
            return bool(trade_clock.is_trading_day(n.date()))
        except Exception:  # noqa: BLE001
            pass
    return n.weekday() < 5


def _in_session(now: datetime | None = None, trade_clock: Any = None) -> bool:
    """是否在连续竞价时段（交易日 09:30–11:30 / 13:00–15:00）。"""
    n = now or datetime.now()
    if not _is_trading_day_safe(n, trade_clock):
        return False
    t = n.time()
    return (_dtime(9, 30) <= t <= _dtime(11, 30)) or (_dtime(13, 0) <= t <= _dtime(15, 0))


def _in_active_window(now: datetime | None = None, trade_clock: Any = None) -> bool:
    """QuoteFeed 活跃窗口（交易日 09:15–15:05）。"""
    n = now or datetime.now()
    if not _is_trading_day_safe(n, trade_clock):
        return False
    t = n.time()
    return _dtime(9, 15) <= t <= _dtime(15, 5)


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or abs(f) == float("inf"):
        return None
    return f


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _fmt_tick_time(v: Any) -> str | None:
    ts = _num(v)
    if ts is None or ts <= 0:
        return None
    if ts > 1e11:
        ts /= 1000.0
    try:
        return datetime.fromtimestamp(ts).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return None


def _fresh_from_time(quote_time: Any, window_s: int = FRESH_WINDOW_S) -> bool:
    try:
        s = str(quote_time or "")
        if len(s) < 5:
            return False
        h, m = int(s[0:2]), int(s[3:5])
        sec = int(s[6:8]) if len(s) >= 8 else 0
        qsec = h * 3600 + m * 60 + sec
        n = datetime.now()
        nsec = n.hour * 3600 + n.minute * 60 + n.second
        return 0 <= nsec - qsec <= window_s
    except (TypeError, ValueError):
        return False


def _levels(prices: Any, vols: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    plist = list(prices) if isinstance(prices, (list, tuple)) else []
    vlist = list(vols) if isinstance(vols, (list, tuple)) else []
    for i, raw in enumerate(plist[:MAX_LEVELS]):
        price = _num(raw)
        if price is None or price <= 0:
            continue
        vol = _int(vlist[i]) if i < len(vlist) else None
        out.append({"price": round(price, 3), "vol": vol})
    return out


def code_keys(code: str, to_ts_code_fn: Any = to_ts_code_pure) -> list[str]:
    raw = str(code or "").strip()
    if not raw:
        return []
    out = [raw]
    ts = to_ts_code_fn(raw)
    for cand in (ts, raw.upper(), raw.lower()):
        if cand and cand not in out:
            out.append(cand)
    return out


def parse_tick(code: str, payload: Any, now: float, mono_now: float) -> dict[str, Any] | None:
    row: Any = payload
    if isinstance(payload, (list, tuple)):
        if not payload:
            return None
        row = payload[-1]
    if row is None:
        return None
    if not isinstance(row, dict):
        row = {
            k: getattr(row, k, None)
            for k in ("lastPrice", "lastClose", "bidPrice", "bidVol", "askPrice", "askVol", "time")
        }
    quote_time = _fmt_tick_time(row.get("time"))
    last = _num(row.get("lastPrice"))
    pre_close = _num(row.get("lastClose"))
    if not last or last <= 0 or not pre_close or pre_close <= 0:
        return None
    return {
        "code": code,
        "last": last,
        "pre_close": pre_close,
        "bids": _levels(row.get("bidPrice"), row.get("bidVol")),
        "asks": _levels(row.get("askPrice"), row.get("askVol")),
        "quote_time": quote_time,
        "ts": now,
        "_ts_init": now,
        "mono": mono_now,
        "fresh": _fresh_from_time(quote_time),
    }


def build_quote_view(tick: dict[str, Any], now_mono: float, now_wall: float) -> dict[str, Any] | None:
    mono = tick.get("mono")
    ts_val = float(tick.get("ts") or 0.0)
    ts_init = tick.get("_ts_init")
    if mono is not None and (ts_init is None or ts_val == float(ts_init)):
        age = max(0.0, now_mono - float(mono))
    else:
        age = now_wall - ts_val
    if age > TICK_MAX_AGE_S:
        return None
    out = dict(tick)
    out.pop("_ts_init", None)
    out["bids"] = [dict(x) for x in tick.get("bids") or []]
    out["asks"] = [dict(x) for x in tick.get("asks") or []]
    out["age_s"] = round(age, 3)
    out["fresh"] = _fresh_from_time(out.get("quote_time"))
    return out


def apply_order_overlay(base: dict[str, Any], qm: dict[str, Any] | None) -> dict[str, Any]:
    if qm is not None and float(qm.get("age_s") if qm.get("age_s") is not None else 999.0) <= OVERLAY_WINDOW_S:
        if qm.get("last") is not None:
            base["last"] = qm["last"]
        if qm.get("bids"):
            base["bids"] = [dict(x) for x in qm["bids"]]
        if qm.get("asks"):
            base["asks"] = [dict(x) for x in qm["asks"]]
        if qm.get("quote_time"):
            base["quote_time"] = qm["quote_time"]
        base["fresh"] = _fresh_from_time(qm.get("quote_time"))
        base["src"] = "qmt"
        base["qmt_age_s"] = round(float(qm.get("age_s") or 0.0), 3)
    else:
        base["src"] = "eltdx"
    return base


def enqueue_latest(q: "queue.Queue[dict[str, Any]]", tick: dict[str, Any]) -> bool:
    try:
        q.put_nowait(tick)
        return False
    except queue.Full:
        pass
    try:
        q.get_nowait()
    except queue.Empty:
        pass
    try:
        q.put_nowait(tick)
    except queue.Full:
        pass
    return True


def drain_batch(q: "queue.Queue[dict[str, Any]]", first: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    batch: dict[str, dict[str, Any]] = {}
    if isinstance(first, dict):
        batch[str(first.get("code") or "")] = first
    while True:
        try:
            tick = q.get_nowait()
        except queue.Empty:
            break
        batch[str(tick.get("code") or "")] = tick
    batch.pop("", None)
    return batch


def collect_new_codes(codes: Any, existing: set[str], to_ts_code_fn: Any = to_ts_code_pure) -> list[str]:
    if isinstance(codes, str):
        codes = [codes]
    add: list[str] = []
    for raw in codes or ():
        key = str(raw or "").strip()
        if not key:
            continue
        ts = to_ts_code_fn(key) or key
        if ts not in existing:
            existing.add(ts)
            add.append(ts)
    return add


def format_status(
    *, state: str, connected: bool, subs: list[str], codes: list[str],
    tick_count: int, last_mono: float | None, last_str: str | None,
    recon: int, err: str | None, queue_len: int, dropped: int,
    listener_errors: int, has_interest: bool, interest_errors: int,
    host: str, port: int, now_mono: float,
) -> dict[str, Any]:
    age = None if last_mono is None else round(max(0.0, now_mono - last_mono), 1)
    return {
        "state": state,
        "connected": connected,
        "subscribed": subs,
        "subscribed_count": len(subs),
        "codes": codes,
        "codes_count": len(codes),
        "tick_count": tick_count,
        "last_tick_at": last_str,
        "last_tick_age_s": age,
        "reconnect_count": recon,
        "error": err,
        "queue_len": queue_len,
        "dropped": dropped,
        "listener_errors": listener_errors,
        "interest_provider": has_interest,
        "interest_errors": interest_errors,
        "host": f"{host}:{port}",
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def dispatch_listeners(
    listeners: list[Any], stop_evt: Any, batch: dict[str, dict[str, Any]], on_error: Any,
) -> None:
    for fn in listeners:
        if stop_evt is not None and stop_evt.is_set():
            break
        try:
            fn(batch)
        except Exception:  # noqa: BLE001
            on_error()


def join_threads(threads: list[Any], current_thread: Any, timeout: float = 2.0) -> None:
    for th in threads:
        if th is current_thread:
            continue
        try:
            th.join(timeout=timeout)
        except Exception:  # noqa: BLE001
            pass


def compute_new_subscriptions(codes: set[str], subscribed: set[str]) -> list[str]:
    return [c for c in sorted(codes) if c not in subscribed]


def probe_xt_ready(xt: Any) -> bool:
    probe = getattr(xt, "qmt_port_open", None)
    ok = probe() if callable(probe) else xt.connect()
    if not ok:
        raise RuntimeError("行情源不可达")
    return True
