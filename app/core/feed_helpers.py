"""core/feed.py 辅助纯函数与常量（从 feed.py 拆出，零连接、零线程）。"""

from __future__ import annotations

import queue
import time
from datetime import datetime, time as _dtime
from typing import Any

from app.core import quotes

# ---------------------------------------------------------------- 常量（口径）

# 回调队列上限：QMT 整推一秒可能上百条，消费者慢一拍也不该丢行情；
# 但**必须**有上限——否则行情端抖动 + 消费者卡死会把内存吃光。
QUEUE_MAXSIZE = 20000
# 队列满时丢弃计数上限（仅用于 status 观测，不做限流）
TICK_MAX_AGE_S = 300.0        # `quote()` 超过 5 分钟视为不可用（返回 None）
OVERLAY_WINDOW_S = 5.0        # `order_quote()` 只吃 5 秒内的 QMT tick
FRESH_WINDOW_S = 120          # fresh 口径与旧 8800 一致：0 <= now_sec - quote_sec <= 120
# supervisor 巡检间隔：保证 `ensure()` 的新代码 ≤1s 内补订阅
SUPERVISOR_INTERVAL_S = 1.0
# 非交易窗口（盘后/周末/节假日）休眠间隔，避免 1s/0.5s/5s 高频空转
OFFSESSION_SUPERVISOR_S = 30.0
OFFSESSION_POLL_S = 60.0
CONSUME_IDLE_TIMEOUT_S = 5.0
# 「订阅清单」重读间隔（4.1.3b）：`set_interest_provider(fn)` 注入的 fn 每 15 秒取一次，
# 持仓/条件单/挂单一变就能在 15s 内被 `ensure()` 增量补订阅。
INTEREST_INTERVAL_S = 15.0
# 五档档数（与 quotes.QUOTE5_MAX_LEVELS 同口径，最多推 5 档）
MAX_LEVELS = 5


# ---------------------------------------------------------------- 交易时段


def _is_trading_day_safe(n: datetime) -> bool:
    try:
        from app.core import trade_clock  # noqa: PLC0415
        return bool(trade_clock.is_trading_day(n.date()))
    except Exception:  # noqa: BLE001
        return n.weekday() < 5


def _in_session(now: datetime | None = None) -> bool:
    """是否在连续竞价时段（交易日 09:30–11:30 / 13:00–15:00；日历不可用按工作日兜底）。"""
    n = now or datetime.now()
    if not _is_trading_day_safe(n):
        return False
    t = n.time()
    return (_dtime(9, 30) <= t <= _dtime(11, 30)) or (_dtime(13, 0) <= t <= _dtime(15, 0))


def _in_active_window(now: datetime | None = None) -> bool:
    """QuoteFeed 活跃窗口（交易日 09:15–15:05，含盘前预连与收盘尾盘；窗口外休眠 IDLE）。"""
    n = now or datetime.now()
    if not _is_trading_day_safe(n):
        return False
    t = n.time()
    return _dtime(9, 15) <= t <= _dtime(15, 5)


# ---------------------------------------------------------------- 小工具


def _num(v: Any) -> float | None:
    """转 float；非有限数（NaN/inf）或不可转 → None（不补零、不编造）。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or abs(f) == float("inf"):   # NaN / inf
        return None
    return f


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _fmt_tick_time(v: Any) -> str | None:
    """行情 `time`（**毫秒**时间戳）→ `HH:MM:SS`；非法 → None。

    兼容两种上游：毫秒（>1e11）与秒（旧端个别接口）。
    """
    ts = _num(v)
    if ts is None or ts <= 0:
        return None
    if ts > 1e11:                 # 毫秒
        ts /= 1000.0
    try:
        return datetime.fromtimestamp(ts).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return None


def _fresh_from_time(quote_time: Any, window_s: int = FRESH_WINDOW_S) -> bool:
    """`quote_time`（HH:MM:SS）是否在当前时刻前 window_s 秒内。

    优先复用 `quotes._fresh_from_time`（旧 8800 逐字移植，跨零点判 False 的口径一致）；
    拿不到（被改名/缺失）时走本文件的等价实现，**不因缺函数而判 True**。
    """
    fn = getattr(quotes, "_fresh_from_time", None)
    if callable(fn):
        try:
            return bool(fn(quote_time))
        except Exception:  # noqa: BLE001 - 兜底走下面的等价实现
            pass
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
    """`bidPrice`/`bidVol`（或 ask 同理）→ `[{price, vol}]`，只留 price>0 的前 5 档。

    `vol` 保持 QMT 原样（单位：手），`price` round(3)；
    价格非正 / 字段缺失一律跳过该档——**留空比填 0 安全**（0 会被当成有效档位）。
    """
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


def code_keys(code: str, to_ts_code_fn: Any) -> list[str]:
    """一条代码的可能键：原样 + `600519.SH` + 小写前缀形式（订阅/查询混用都能命中）。"""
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
    """单条 tick → `{code,last,pre_close,bids,asks,quote_time,ts,fresh}`；坏数据 → None。"""
    row: Any = payload
    if isinstance(payload, (list, tuple)):
        if not payload:
            return None
        row = payload[-1]
    if row is None:
        return None
    if not isinstance(row, dict):
        row = {k: getattr(row, k, None) for k in
               ("lastPrice", "lastClose", "bidPrice", "bidVol",
                "askPrice", "askVol", "time")}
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
    """内存 tick 副本 + 现算 `fresh` / `age_s`；超过 TICK_MAX_AGE_S 返回 None。"""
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
    """eltdx 打底 + 5 秒内整推盘口覆盖（`last`/`bids`/`asks`/`quote_time`/`fresh`/`src`）。"""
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
    """入队；队列满时先丢最旧一条再入队，返回是否发生丢弃。"""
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
    """清空队列并按 code 去重合并，只保留每个标的最新一条 tick。"""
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


def collect_new_codes(codes: Any, existing: set[str], to_ts_code_fn: Any) -> list[str]:
    """把输入代码列表规整并筛选出尚未登记的新代码。"""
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
    """装配 QuoteFeed 对外状态字典。"""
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
    """把批量 tick 逐个派发给已注册 listener；单回调异常只记数不影响其余 listener。"""
    for fn in listeners:
        if stop_evt is not None and stop_evt.is_set():
            break
        try:
            fn(batch)
        except Exception:  # noqa: BLE001
            on_error()


def join_threads(threads: list[Any], current_thread: Any, timeout: float = 2.0) -> None:
    """等待后台线程退出；清理路径不抛。"""
    for th in threads:
        if th is current_thread:
            continue
        try:
            th.join(timeout=timeout)
        except Exception:  # noqa: BLE001
            pass


def compute_new_subscriptions(codes: set[str], subscribed: set[str]) -> list[str]:
    """返回尚未登记的排序代码列表（只增不减）。"""
    return [c for c in sorted(codes) if c not in subscribed]


def probe_xt_ready(xt: Any) -> bool:
    """探活行情模块（支持 qmt_port_open 或旧 connect() 两种形状）。"""
    probe = getattr(xt, "qmt_port_open", None)
    ok = probe() if callable(probe) else xt.connect()
    if not ok:
        raise RuntimeError("行情源不可达")
    return True
