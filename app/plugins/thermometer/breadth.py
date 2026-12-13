# -*- coding: utf-8 -*-
"""同源 880005/880006 涨跌家数（`/api/p/thermometer/breadth_880`）。

数据只经 `ctx.quotes` / `ctx.trade_clock` / `ctx.cache_read` / `ctx.cache_write` 取得；
本文件不直连数据库、不发 HTTP、不写生产文件。
"""

from __future__ import annotations

import copy
import datetime as _dt
import threading
import time
from typing import Any, Dict, List, Optional

from app.core.contract import get_sim_context, is_replay
from app.shared.values import is_finite as _finite, is_postclose as _is_postclose

# 880005/880006 日线「末根距今 ≤ N 自然日」才算新鲜（旧 server.py:107 BREADTH_880_STALE_DAYS）
BREADTH_880_STALE_DAYS = 30

# 盘后落盘（2026-11-07）：涨跌家数每次现取两块快照 + 两条日线，重启后首屏要重拉。
# 收盘后数据固定 → 落盘；失效 = 数据日 ≠ 当前应有交易日（`trade_clock.expected_data_date8`）。
# 三道铁律：空/降级不写｜失败不写｜数据日不符当 miss。路径归 core，本文件不碰文件系统。
BREADTH_DISK_NAME = "breadth_880"

# 盘中进程内短 TTL 缓存（15s）与 15:01+ 收盘内存定格（零盘中写盘、消除每 20s 重复打 eltdx）
BREADTH_MEM_TTL_S = 15.0
_BREADTH_MEM_LOCK = threading.Lock()
_BREADTH_MEM_CACHE: Dict[tuple, Dict[str, Any]] = {}


def _now_dt() -> _dt.datetime:
    return _dt.datetime.now()


def _now_mono() -> float:
    return time.monotonic()


def reset_breadth_cache() -> None:
    """测试隔离用：清空进程内 breadth_880 内存缓存。"""
    with _BREADTH_MEM_LOCK:
        _BREADTH_MEM_CACHE.clear()


def _is_close_frozen(ctx: Any, now_dt: _dt.datetime) -> bool:
    """判定当前是否已过当日收盘定格点（>=15:01 且不在连续竞价窗）。"""
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "in_continuous_session", None) if tc is not None else None
    in_sess = False
    if callable(fn):
        try:
            in_sess = bool(fn(now_dt))
        except TypeError:
            try:
                in_sess = bool(fn())
            except Exception:  # noqa: BLE001
                in_sess = False
        except Exception:  # noqa: BLE001
            in_sess = False
    else:
        hm = (now_dt.hour, now_dt.minute)
        in_sess = (now_dt.weekday() < 5) and (((9, 25) <= hm <= (11, 32)) or ((12, 58) <= hm <= (15, 2)))
    if in_sess:
        return False
    return (now_dt.hour, now_dt.minute) >= (15, 1)


def _expected_date8(ctx: Any) -> str:
    """当前「应该看到」的数据日（YYYYMMDD）；门面不可用 → 空串（不读不写盘）。"""
    try:
        return str(ctx.trade_clock.expected_data_date8() or "")
    except Exception:  # noqa: BLE001
        return ""


def _breadth_ready(today: Any) -> bool:
    """涨跌家数关键字段齐且非空才算有数据（空/降级不得落盘，也不得命中）。

    total 一起要求：flat = total − up − down，缺 total 的 flat 也是推导值。
    """
    if not isinstance(today, dict):
        return False
    return all(_finite(today.get(k)) for k in
               ("up", "down", "total", "limit_up", "limit_down"))


def _breadth_disk_get(ctx: Any, date8: str) -> Optional[Dict[str, Any]]:
    """盘后读盘：数据日必须等于应有交易日，payload 关键字段必须齐。不符 → None（现算）。"""
    if not date8:
        return None
    try:
        doc = ctx.cache_read(BREADTH_DISK_NAME)
    except Exception:  # noqa: BLE001 - 首次/未声明/损坏 → 现算
        return None
    if not isinstance(doc, dict) or str(doc.get("date") or "") != date8:
        return None
    today, prev = doc.get("today"), doc.get("prev")
    if not _breadth_ready(today) or not isinstance(prev, dict):
        return None
    return {"today": copy.deepcopy(today), "prev": copy.deepcopy(prev)}


def _breadth_disk_put(ctx: Any, date8: str, body: Dict[str, Any]) -> None:
    """盘后写盘：只在数据日 == 应有交易日、且涨跌家数有效时写（空/降级不写）。"""
    if not date8 or not _breadth_ready(body.get("today")):
        return
    try:
        ctx.cache_write(BREADTH_DISK_NAME, {"date": date8,
                                            "today": body["today"], "prev": body["prev"]})
    except Exception:  # noqa: BLE001 - 写失败只是下次多拉一次，不影响响应
        pass


def _safe_quotes(ctx: Any) -> Any:
    try:
        return getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001 - 未声明或单测未注入 quotes 时安全降级
        return None


def _snapshots_from_live_indices(ctx: Any) -> Dict[str, tuple]:
    """优先从统一 LiveQuoteHub.live_indices() 取 880005/880006 广度快照（与 ops/panic_calc 共享缓存）。"""
    quotes = _safe_quotes(ctx)
    fn = getattr(quotes, "live_indices", None) if quotes is not None else None
    if not callable(fn):
        return {}
    try:
        idx_map = fn(wait_s=0.5) or {}
    except TypeError:
        try:
            idx_map = fn() or {}
        except Exception:  # noqa: BLE001
            return {}
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(idx_map, dict) or not idx_map:
        return {}
    out: Dict[str, tuple] = {}
    for code in ("880005", "880006"):
        rec = idx_map.get(f"{code}.SH") or idx_map.get(f"sh{code}") or idx_map.get(code)
        if not isinstance(rec, dict):
            continue
        last = rec.get("price") if rec.get("price") is not None else rec.get("last")
        open_ = rec.get("open")
        high = rec.get("high")
        amount = rec.get("amount")
        if not _finite(last) or not _finite(open_):
            continue
        out[code] = (
            int(round(float(last))),
            int(round(float(open_))),
            int(round(float(high))) if _finite(high) else None,
            float(amount) if _finite(amount) else None,
        )
    return out


def _snapshot_880(ctx: Any, code: str) -> Optional[tuple]:
    """880005/880006 快照 → (last, open, high, amount) 或 None（不可达/字段缺失）。

    旧 server.py `_eltdx_880_snapshot` 同口径，但连接改走 `ctx.quotes` 门面（禁自连行情源）。
    880005：last=涨, open=跌, high=总数, amount=成交额（元）；880006：last=涨停, open=跌停。
    """
    try:
        res = ctx.quotes.call("quotes.get_snapshots", ["sh" + code])
        # `quotes.get_snapshots` 返回快照列表（旧端同：`snaps[0]`）；
        # 兼容未来返回分页对象（有 .records / .snapshots）的形态。
        if isinstance(res, (list, tuple)):
            recs = list(res)
        else:
            recs = list(getattr(res, "snapshots", None) or getattr(res, "records", None) or ())
        snap = recs[0] if recs else None
        if snap is None:
            return None
        last = getattr(snap, "last_price", None)
        open_ = getattr(snap, "open_price", None)
        high = getattr(snap, "high_price", None)
        amount = getattr(snap, "amount", None)
        if not _finite(last) or not _finite(open_):
            return None
        return (int(round(float(last))), int(round(float(open_))),
                int(round(float(high))) if _finite(high) else None,
                float(amount) if _finite(amount) else None)
    except Exception:  # noqa: BLE001 - 行情源不可用一律降级为 None
        return None


def _count_880(value: Any) -> Optional[int]:
    """家数值归一为 int（行情门面给 float；旧端从 .day 整数 //100 得 int）。"""
    return int(round(float(value))) if _finite(value) else None


def _day_880(ctx: Any, code: str, count: int = 6) -> List[tuple]:
    """880005/880006 日线 → [(YYYYMMDD:int, open, high, close, amount)]（升序）。

    旧端 `_read_880_day`（`engine/server.py:899-919`）直读 vipdoc `sh{code}.day` 二进制
    （32B/条，`struct.unpack('<IIIIIfII')`）。插件不得直读二进制文件、vipdoc 不在任何白名单，
    改走 `ctx.quotes.daily_bars`（`app/core/quotes.py:262`，同一份通达信日线，价格已 /100）。
    因此本函数得到的 o/h/c **不再** //100（旧端 `.day` 里存的是 ×100 的整数）。
    不可用 → []（调用方按「昨日不可得」降级，不编造）。
    """
    try:
        bars = ctx.quotes.daily_bars("sh" + code, count=count)
    except Exception:  # noqa: BLE001 - 行情源不可用 / 未注入 → 空表
        return []
    out: List[tuple] = []
    for bar in bars or []:
        t = getattr(bar, "time", None)
        if not hasattr(t, "strftime"):
            continue
        try:
            d = int(t.strftime("%Y%m%d"))
        except (TypeError, ValueError):
            continue
        out.append((d, getattr(bar, "open", None), getattr(bar, "high", None),
                    getattr(bar, "close", None), getattr(bar, "amount", None)))
    out.sort(key=lambda r: r[0])
    return out


def _prev_880(ctx: Any, today8: str, rows5: Optional[List[tuple]] = None) -> Dict[str, Any]:
    """昨日条（旧 8800 `_breadth_880_prev`，`engine/server.py:935-977` 逐条照搬语义）。"""
    prev: Dict[str, Any] = {"date": None, "up": None, "down": None, "flat": None,
                            "limit_up": None, "limit_down": None, "amount": None}
    try:
        t_int = int(today8)
        today = _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return prev

    rows5 = _day_880(ctx, "880005") if rows5 is None else rows5
    rows6 = _day_880(ctx, "880006")
    anchor = 0
    for rows in (rows5, rows6):
        if rows:
            anchor = max(anchor, min(int(rows[-1][0]), t_int))
    if not anchor:                     # 两源都没有日线 → 昨日不可得
        return prev

    def _pick(rows: List[tuple]) -> Optional[tuple]:
        if not rows:
            return None
        try:
            gap = (today - _dt.datetime.strptime(str(rows[-1][0]), "%Y%m%d")).days
        except ValueError:
            return None
        if gap > BREADTH_880_STALE_DAYS:   # 防旧文件冒充昨日
            return None
        for row in reversed(rows):
            if row[0] < anchor:            # 严格早于快照交易日（末根 = 快照当日，必须跳过）
                return row
        return None

    r5 = _pick(rows5)
    r6 = _pick(rows6)
    if r5 is not None:
        d, open_, high, close, amount = r5
        up, down, total = _count_880(close), _count_880(open_), _count_880(high)
        prev.update({"date": str(d), "up": up, "down": down,
                     "amount": float(amount) if _finite(amount) else None})
        if total is not None and up is not None and down is not None and total >= up + down:
            prev["flat"] = total - up - down
    if r6 is not None:
        prev["limit_up"], prev["limit_down"] = _count_880(r6[3]), _count_880(r6[1])
        if prev["date"] is None:
            prev["date"] = str(r6[0])
    return prev


def _is_sim_replay(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _replay_sim_context(ctx: Any) -> Any:
    sim = getattr(ctx, "sim", None)
    fn = getattr(sim, "get_sim_context", None) if sim is not None else None
    if callable(fn):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            pass
    return get_sim_context()


def _minute_880(ctx: Any, code: str) -> List[Any]:
    """回放态读 `sh880005` / `sh880006` 当日截断 1m 分时（走 ctx.quotes.minute_bars）。"""
    quotes = _safe_quotes(ctx)
    fn = getattr(quotes, "minute_bars", None) if quotes is not None else None
    if not callable(fn):
        return []
    try:
        rows = fn("sh" + code, count=241)
    except TypeError:
        try:
            rows = fn("sh" + code)
        except Exception:  # noqa: BLE001
            return []
    except Exception:  # noqa: BLE001
        return []
    return list(rows or ())


def _replay_prev_880(
    today8: str,
    rows5: List[tuple],
    rows6: List[tuple],
) -> Dict[str, Any]:
    """回放态昨日广度：从日线严格取 `< today8` 的最近一根（防 `rows[-1]` 已是昨日被误跳）。"""
    prev: Dict[str, Any] = {
        "date": None, "up": None, "down": None, "flat": None,
        "limit_up": None, "limit_down": None, "amount": None,
    }
    try:
        t_int = int(today8)
        today = _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return prev

    def _pick(rows: List[tuple]) -> Optional[tuple]:
        for row in reversed(rows):
            if row[0] >= t_int:
                continue
            try:
                gap = (today - _dt.datetime.strptime(str(row[0]), "%Y%m%d")).days
            except ValueError:
                return None
            if gap > BREADTH_880_STALE_DAYS:
                return None
            return row
        return None

    r5 = _pick(rows5)
    r6 = _pick(rows6)
    if r5 is not None:
        d, open_, high, close, amount = r5
        up, down, total = _count_880(close), _count_880(open_), _count_880(high)
        prev.update({
            "date": str(d),
            "up": up,
            "down": down,
            "amount": float(amount) if _finite(amount) else None,
        })
        if total is not None and up is not None and down is not None and total >= up + down:
            prev["flat"] = total - up - down
    if r6 is not None:
        prev["limit_up"], prev["limit_down"] = _count_880(r6[3]), _count_880(r6[1])
        if prev["date"] is None:
            prev["date"] = str(r6[0])
    return prev


def _build_replay_breadth_880(ctx: Any) -> Dict[str, Any]:
    """回放态广度：通过 ctx.quotes 读 sh880005/sh880006 当日截断 1m + 昨日日线；不可用优雅降级。"""
    sc = _replay_sim_context(ctx)
    as_of_d8 = str(getattr(sc, "as_of_date", "") or "")
    wm_d8 = str(getattr(sc, "daily_watermark", "") or "")
    as_of_time = str(getattr(sc, "as_of_time", "") or "")
    today8 = as_of_d8 or wm_d8
    today: Dict[str, Any] = {
        "date": today8 or None,
        "up": None, "down": None, "flat": None,
        "limit_up": None, "limit_down": None, "total": None,
        "amount": None,
    }
    prev: Dict[str, Any] = {
        "date": None, "up": None, "down": None, "flat": None,
        "limit_up": None, "limit_down": None, "amount": None,
    }
    if _safe_quotes(ctx) is None:
        return {"today": today, "prev": prev, "sim_sealed": True}

    rows5 = _day_880(ctx, "880005", count=6)
    rows6 = _day_880(ctx, "880006", count=6)
    if today8:
        prev = _replay_prev_880(today8, rows5, rows6)

    prev_total: Optional[int] = None
    if rows5 and today8:
        try:
            t_int = int(today8)
        except (TypeError, ValueError):
            t_int = 0
        for row in reversed(rows5):
            if t_int and row[0] < t_int:
                prev_total = _count_880(row[2])
                break

    bars5 = _minute_880(ctx, "880005")
    bars6 = _minute_880(ctx, "880006")
    if bars5:
        last5 = bars5[-1]
        up = _count_880(getattr(last5, "close", None))
        has_ohlc = any(
            (_count_880(getattr(b, "high", None)) != _count_880(getattr(b, "close", None)))
            or (_count_880(getattr(b, "low", None)) != _count_880(getattr(b, "close", None)))
            for b in bars5
        )
        amt_sum = 0.0
        has_amt = False
        for b in bars5:
            a = getattr(b, "amount", None)
            if _finite(a) and float(a) > 0:
                amt_sum += float(a)
                has_amt = True
        today["up"] = up
        if has_amt:
            today["amount"] = amt_sum
        if has_ohlc:
            highs = [_count_880(getattr(b, "high", None)) for b in bars5]
            total = max((h for h in highs if h is not None), default=None)
            flat = _count_880(getattr(last5, "low", None))
            if total is not None and up is not None and flat is not None and total >= up + flat:
                today["total"] = total
                today["flat"] = flat
                today["down"] = total - up - flat
            elif total is not None and up is not None and total >= up:
                today["total"] = total
                today["down"] = total - up
        elif prev_total is not None and up is not None and prev_total >= up:
            today["total"] = prev_total
            today["down"] = prev_total - up

    if bars6:
        last6 = bars6[-1]
        today["limit_up"] = _count_880(getattr(last6, "close", None))

    # 补充：若 sim.quotes 的 live_indices 返回 880005/880006 快照，填补缺失字段
    hub_snaps = _snapshots_from_live_indices(ctx)
    s5 = hub_snaps.get("880005")
    if s5 is not None:
        up, down, total, amount = s5
        if today["up"] is None:
            today["up"] = up
        if today["down"] is None:
            today["down"] = down
        if today["amount"] is None and amount is not None:
            today["amount"] = amount
        if today["total"] is None and total is not None and today["up"] is not None and today["down"] is not None:
            if total >= today["up"] + today["down"]:
                today["total"] = total
                today["flat"] = total - today["up"] - today["down"]
    s6 = hub_snaps.get("880006")
    if s6 is not None:
        if today["limit_up"] is None:
            today["limit_up"] = s6[0]
        if today["limit_down"] is None:
            today["limit_down"] = s6[1]

    # 15:00 收盘后（或 1m 不可用时），若当日日线已就位，用精确日线补全（尤其 limit_down / 收盘精确值）
    if today8 and (not bars5 or (as_of_time >= "15:00:00")):
        try:
            t_int = int(today8)
        except (TypeError, ValueError):
            t_int = 0
        if t_int:
            r5_today = next((r for r in reversed(rows5) if r[0] == t_int), None)
            if r5_today is not None:
                _, open_, high, close, amount = r5_today
                up_d, down_d, total_d = _count_880(close), _count_880(open_), _count_880(high)
                if up_d is not None and (today["up"] is None or as_of_time >= "15:00:00"):
                    today["up"] = up_d
                if down_d is not None and (today["down"] is None or as_of_time >= "15:00:00"):
                    today["down"] = down_d
                if total_d is not None and today["up"] is not None and today["down"] is not None and total_d >= today["up"] + today["down"]:
                    today["total"] = total_d
                    today["flat"] = total_d - today["up"] - today["down"]
                if _finite(amount) and (today["amount"] is None or as_of_time >= "15:00:00"):
                    today["amount"] = float(amount)
            r6_today = next((r for r in reversed(rows6) if r[0] == t_int), None)
            if r6_today is not None:
                lu_d, ld_d = _count_880(r6_today[3]), _count_880(r6_today[1])
                if lu_d is not None and (today["limit_up"] is None or as_of_time >= "15:00:00"):
                    today["limit_up"] = lu_d
                if ld_d is not None and today["limit_down"] is None:
                    today["limit_down"] = ld_d

    has_any = any(today.get(k) is not None for k in ("up", "down", "limit_up", "amount")) or (prev.get("up") is not None)
    if not has_any:
        return {"today": today, "prev": prev, "sim_sealed": True}
    return {"today": today, "prev": prev}


def build_breadth_880(ctx: Any) -> Dict[str, Any]:
    """同源 880005/880006 涨跌家数（旧 8800 `api_breadth_880`，`engine/server.py:979-987`）。

    today ← 优先统一 LiveQuoteHub.live_indices()（缺失再回退 `quotes.get_snapshots`）；
    prev  ← 880005/880006 昨日日线（复用了首轮 `sh880005` 日线，去重双查）。

    缓存分层：
    - 盘后（`postclose`）优先读落盘缓存（重启后首屏零 RPC）；
    - 盘中 / 收盘过渡期走进程内 `_BREADTH_MEM_CACHE`（连续竞价 15s TTL，>=15:01 当日内存定格，
      零盘中磁盘 IO，彻底消除 20s 轮询 × 5 RPC 拥堵）；
    - 回放态走 `ctx.quotes`（由 `sim.quotes` 钩子承接 `sh880005`/`sh880006` 当日截断 1m + 昨日日线），
      绝不污染 `_BREADTH_MEM_CACHE` 或磁盘缓存。
    """
    if _is_sim_replay(ctx):
        return _build_replay_breadth_880(ctx)
    postclose = _is_postclose(ctx)
    expected8 = _expected_date8(ctx) if postclose else ""
    if postclose:
        hit = _breadth_disk_get(ctx, expected8)
        if hit is not None:
            return hit

    now_dt = _now_dt()
    now_mono = _now_mono()
    wall_day8 = now_dt.strftime("%Y%m%d")
    ctx_key = (id(ctx), id(_safe_quotes(ctx)))
    frozen_now = _is_close_frozen(ctx, now_dt)

    if not postclose:
        with _BREADTH_MEM_LOCK:
            entry = _BREADTH_MEM_CACHE.get(ctx_key)
            if isinstance(entry, dict):
                same_day = str(entry.get("wall_day8") or "") == wall_day8
                if same_day and entry.get("frozen") and frozen_now:
                    return copy.deepcopy(entry["body"])
                if same_day and (now_mono - float(entry.get("at") or 0.0)) < BREADTH_MEM_TTL_S:
                    return copy.deepcopy(entry["body"])

    snap8 = ""
    rows5_all: List[tuple] = []
    try:
        rows5_all = _day_880(ctx, "880005")
        if rows5_all:
            snap8 = str(rows5_all[-1][0])
    except Exception:  # noqa: BLE001 - 取不到日线 → 退回自然日（与旧行为一致）
        snap8 = ""
        rows5_all = []
    today8 = snap8 or wall_day8
    today: Dict[str, Any] = {"date": today8, "up": None, "down": None, "flat": None,
                             "limit_up": None, "limit_down": None, "total": None,
                             "amount": None}

    hub_snaps = _snapshots_from_live_indices(ctx)
    s5 = hub_snaps.get("880005")
    if s5 is None:
        s5 = _snapshot_880(ctx, "880005")
    if s5 is not None:
        up, down, total, amount = s5
        today["up"], today["down"], today["amount"] = up, down, amount
        if total is not None and total >= up + down:
            today["total"] = total
            today["flat"] = total - up - down
    s6 = hub_snaps.get("880006")
    if s6 is None:
        s6 = _snapshot_880(ctx, "880006")
    if s6 is not None:
        today["limit_up"], today["limit_down"] = s6[0], s6[1]
    body = {"today": today, "prev": _prev_880(ctx, today8, rows5=rows5_all)}

    if _breadth_ready(today) and not postclose:
        with _BREADTH_MEM_LOCK:
            if len(_BREADTH_MEM_CACHE) > 32:
                _BREADTH_MEM_CACHE.clear()
            _BREADTH_MEM_CACHE[ctx_key] = {
                "at": now_mono,
                "wall_day8": wall_day8,
                "frozen": frozen_now,
                "body": copy.deepcopy(body),
            }

    if postclose:
        data8 = str(today.get("date") or expected8)
        if data8 == expected8:
            _breadth_disk_put(ctx, data8, body)
    return body
