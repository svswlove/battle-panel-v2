"""行情源门面（v1）：单例 TdxClient、短 TTL 缓存、代码归一，并转口 F10 与下单快照模块。"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Callable

from .paths import WS
from .quotes_ex import (
    DEFAULT_INTL_CODES,
    GLOBAL_INDEX_SPECS,
    global_ex_intraday as _global_ex_intraday_live,
    global_ex_kline as _global_ex_kline_live,
    global_ex_quote as _global_ex_quote_live,
    global_ex_ticks as _global_ex_ticks_live,
    reset_ex_cache as _reset_ex_cache,
    resolve_global_index,
    search_global_symbols as _search_global_symbols_live,
    warm_global_catalog as _warm_global_catalog_live,
)
from .quotes_f10 import (
    F10_B1_TTL,
    F10_ENDPOINTS,
    F10_ENDPOINT_STATE,
    F10_HTTP_TIMEOUT,
    F10_PROBE_PREFER_MS,
    F10_PROBE_TIMEOUT,
    F10_PROBE_TTL,
    THS_CFG_FILE,
    THS_HTTP_TIMEOUT,
    THS_INDEX_MCP_HOST,
    THS_INDEX_MCP_URL,
    _F10_CLIENT,
    _F10_ENDPOINT,
    _F10_HOSTS,
    _F10_LOCK,
    _f10_build_client,
    _f10_client,
    _f10_endpoint,
    _f10_endpoint_load,
    _f10_endpoint_save,
    _f10_no_proxy,
    _f10_probe_endpoints,
    _no_proxy_hosts,
    _ths_api_key,
    _ths_parse_body,
    _today_str,
    f10_b1_finance as _f10_b1_finance_live,
    f10_b1_flow as _f10_b1_flow_live,
    f10_call as _f10_call_live,
    f10_no_proxy,
    http_get_text as _http_get_text_live,
    money_flow_daily as _money_flow_daily_live,
    ths_index_weekly as _ths_index_weekly_live,
)
from .quotes_order import (
    ATR_PERIOD,
    METRICS_BARS,
    METRICS_TTL,
    METRICS_USE,
    MIN_BARS,
    QUOTE5_MAX_LEVELS,
    _bar_triplet,
    _elapsed_minutes,
    _finite,
    _fmt_hhmmss,
    _fresh_from_time,
    _now_str,
    _quote_level,
    build_quote5_payload,
    compute_atr14,
    compute_ma5,
    elapsed_minutes,
    order_metrics as _order_metrics_live,
    order_quote as _order_quote_live,
)

logger = logging.getLogger(__name__)

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_TTL = 3.0
TICKS_TTL = 20.0
BARS_PAGE = 720

_LOCK = threading.Lock()
_CLIENT: Any = None
_HIST_LOCK = threading.Lock()
_HIST_CLIENT: Any = None

# 只读历史/静态 RPC 白名单（CONTRACT §4.1）：严禁放行任何实时行情/实时排行/当日逐笔 RPC
HIST_ALLOWED_METHODS: frozenset[str] = frozenset({
    "bars.get",
    "minutes.history",
    "trades.history",
    "auctions.series",
    "corporate.adjustment_factors",
    "corporate.capital_changes",
    "codes.all_a_shares",
    "codes.all_etfs",
    "codes.all_indices",
    "codes.etfs",
    "codes.latest_stock_list",
    "helpers.index_members",
    "helpers.board_quotes",
    "helpers.board_members",
    "workdays.is_trading_day",
    "workdays.trading_days",
    "workdays.prev_trading_day",
    "workdays.next_trading_day",
    "workdays.is_workday",
    "workdays.range",
    "workdays.previous_workday",
    "workdays.next_workday",
    "workdays.iter_days",
    "workdays.today",
    "workdays.today_is_workday",
})

_HIST_METHOD_ALIASES: dict[str, str] = {
    "workdays.is_trading_day": "workdays.is_workday",
    "workdays.trading_days": "workdays.range",
    "workdays.prev_trading_day": "workdays.previous_workday",
    "workdays.next_trading_day": "workdays.next_workday",
}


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
    if sfx == "SH":
        return "sh" + body
    if sfx == "SZ":
        return "sz" + body
    if sfx == "BJ":
        return "bj" + body
    if body.startswith("920"):
        return "bj" + body
    head = body[0]
    if head in "659":
        return "sh" + body
    if head in "013":
        return "sz" + body
    if head in "48":
        return "bj" + body
    return None


def to_ts_code(code: str) -> str | None:
    """反向：`sh600519` → `600519.SH`。"""
    g = normalize(code)
    if not g:
        return None
    prefix, body = g[:2], g[2:]
    return body + "." + {"sh": "SH", "sz": "SZ", "bj": "BJ"}[prefix]


def _client() -> Any:
    """懒建单例客户端。不可用返回 None（调用方降级，不抛）。"""
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    try:
        if str(ELTDX_DIR) not in sys.path:
            sys.path.insert(0, str(ELTDX_DIR))
        from eltdx import TdxClient  # noqa: PLC0415

        _CLIENT = TdxClient(timeout=6, probe_hosts=False)
    except Exception:  # noqa: BLE001
        _CLIENT = None
    return _CLIENT


def _drop_client() -> None:
    global _CLIENT
    try:
        if _CLIENT is not None:
            _CLIENT.close()
    except Exception:  # noqa: BLE001
        pass
    _CLIENT = None


def _hist_client() -> Any:
    """懒建只读历史独立连接池（pool_size=4），与实时单例隔离、进程内复用。"""
    global _HIST_CLIENT
    with _HIST_LOCK:
        if _HIST_CLIENT is not None:
            return _HIST_CLIENT
        try:
            if str(ELTDX_DIR) not in sys.path:
                sys.path.insert(0, str(ELTDX_DIR))
            from eltdx import TdxClient  # noqa: PLC0415

            _HIST_CLIENT = TdxClient(timeout=8, probe_hosts=False, pool_size=4)
        except Exception:  # noqa: BLE001
            _HIST_CLIENT = None
        return _HIST_CLIENT


def _drop_hist_client(expected: Any = None) -> None:
    global _HIST_CLIENT
    with _HIST_LOCK:
        if expected is not None and _HIST_CLIENT is not expected:
            return
        cli = _HIST_CLIENT
        _HIST_CLIENT = None
    try:
        if cli is not None:
            cli.close()
    except Exception:  # noqa: BLE001
        pass


def _resolve_hist_callable(cli: Any, fn_name: str) -> Any:
    """按点路径解析客户端方法；若 workdays 别名不存在则透明映射到 eltdx 原生方法。"""
    for cand in (fn_name, _HIST_METHOD_ALIASES.get(fn_name)):
        if not cand:
            continue
        target = cli
        ok = True
        for part in cand.split("."):
            if not hasattr(target, part):
                ok = False
                break
            target = getattr(target, part)
        if ok and callable(target):
            return target
    raise AttributeError(f"eltdx client missing method: {fn_name}")


def hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """只读历史/静态白名单通道（独立 4 连接池，允许回放态按需拉取历史数据）。

    任何不在 `HIST_ALLOWED_METHODS` 内的实时 RPC（如 quotes.get_depth / quotes.get_snapshots /
    minutes.today / trades.today 等）一律抛出 `PermissionError`。
    """
    clean_name = str(fn_name or "").strip()
    if clean_name not in HIST_ALLOWED_METHODS:
        raise PermissionError(f"hist_call 仅放行只读历史/静态白名单 RPC，禁止调用: {fn_name!r}")
    for attempt in (0, 1):
        cli = _hist_client()
        if cli is None:
            return None
        try:
            target = _resolve_hist_callable(cli, clean_name)
            return target(*args, **kwargs)
        except Exception:  # noqa: BLE001
            if attempt == 1:
                return None
            _drop_hist_client(expected=cli)
    return None


def _sim_quotes_dispatch(
    method: str,
    *args: Any,
    default: Any = None,
    **kwargs: Any,
) -> tuple[bool, Any]:
    """回放态实时入口拦截：绝不连 eltdx，委派 `sim.quotes` 钩子；未注册则返回安全空值。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if not _sc.is_replay():
        return False, None
    from app.core.contract import get_hook  # noqa: PLC0415

    hook = get_hook("sim.quotes")
    if callable(hook):
        res = hook(method, _sc.get_sim_context(), *args, **kwargs)
        if res is not None:
            return True, res
    return True, default


def call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """在单例客户端上调用 `fn_name`，断线重建一次；仍失败返回 None。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        return None
    with _LOCK:
        for attempt in (0, 1):
            cli = _client()
            if cli is None:
                return None
            try:
                target = cli
                for part in fn_name.split("."):
                    target = getattr(target, part)
                return target(*args, **kwargs)
            except Exception:  # noqa: BLE001
                if attempt == 1:
                    return None
                _drop_client()
        return None


class _Cache:
    """极简 TTL 缓存：键 → (时间戳, 值)。按标的数量上限淘汰最旧的。"""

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
        """TTL 命中直返；未命中按 key 单飞（singleflight），并发请求共享一次 loader。"""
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


_depth_cache = _Cache(keep=128)
_ticks_cache = _Cache()
_bars_cache = _Cache(keep=256)
_aux_cache = _Cache(keep=128)
_xdxr_cache = _Cache(keep=64)
_B1_FLOW_CACHE = _Cache(keep=256)
_B1_FIN_CACHE = _Cache(keep=256)
_order_metrics_cache = _Cache(keep=512)
_ff_cache = _Cache(keep=1024)
_FF_TTL_S = 12 * 3600.0
_FF_FAIL_COOLDOWN_S = 600.0
_FF_FAIL_UNTIL = 0.0


def depth(glb: str) -> Any:
    """五档快照记录（eltdx `quotes.get_depth` 的 records[0]）；不可用返回 None。"""
    hit_sim, sim_val = _sim_quotes_dispatch("depth", glb, default=None)
    if hit_sim:
        return sim_val

    def _load() -> Any:
        res = call("quotes.get_depth", [glb])
        recs = getattr(res, "records", None) or ()
        return recs[0] if recs else None

    return _depth_cache.get_or_load(glb, DEFAULT_TTL, _load)


def today_ticks(glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]:
    """当日逐笔（按时间升序，最后一条是最新成交）。缓存 TICKS_TTL 秒。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "today_ticks", glb, default=[], pages=pages, page_size=page_size
    )
    if hit_sim:
        return sim_val

    def _load() -> list[Any] | None:
        pages_data: list[list[Any]] = []
        for page in range(pages):
            try:
                part = call("trades.today", glb, start=page * page_size, count=page_size)
            except Exception:  # noqa: BLE001
                break
            if part is None:
                break
            chunk = list(getattr(part, "ticks", ()) or ())
            n = int(getattr(part, "count", 0) or 0)
            if chunk:
                pages_data.append(chunk)
            if n < page_size:
                break
        out: list[Any] = []
        for chunk in reversed(pages_data):
            out.extend(chunk)
        return out or None

    return _ticks_cache.get_or_load(glb, TICKS_TTL, _load) or []


def minute_bars(glb: str, count: int = 241) -> list[Any]:
    """最近一个交易日的 1 分钟线（已按末根日期过滤，升序）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("minute_bars", glb, default=[], count=count)
    if hit_sim:
        return sim_val
    key = f"{glb}:{count}"

    def _load() -> list[Any] | None:
        res = call("bars.get", glb, period="1m", count=max(count, 241) * 2)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        if not rows:
            return None
        last_t = getattr(rows[-1], "time", None)
        last_day = last_t.strftime("%Y%m%d") if hasattr(last_t, "strftime") else ""
        if last_day:
            rows = [
                b for b in rows
                if hasattr(getattr(b, "time", None), "strftime")
                and getattr(b, "time").strftime("%Y%m%d") == last_day
            ]
        rows.sort(key=lambda b: getattr(b, "time", None))
        return rows or None

    return _bars_cache.get_or_load(key, DEFAULT_TTL, _load) or []


def daily_bars(glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
    """最近 N 根日线（升序）。`adjust="qfq"` 直接要前复权。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "daily_bars", glb, default=[], count=count, adjust=adjust
    )
    if hit_sim:
        return sim_val
    key = f"{glb}:d:{count}:{adjust or 'raw'}"

    def _load() -> list[Any] | None:
        kwargs: dict[str, Any] = {"period": "day", "count": count}
        if adjust:
            kwargs["adjust"] = adjust
        res = call("bars.get", glb, **kwargs)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        return rows or None

    return _bars_cache.get_or_load(key, 60.0, _load) or []


def index_daily_bars(ts_code: str, count: int = 40) -> list[dict[str, Any]]:
    """指数日线（eltdx，不复权）→ [{date8, o, h, l, c, amount}] 升序；不可用 → []。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "index_daily_bars", ts_code, default=[], count=count
    )
    if hit_sim:
        return sim_val
    glb = normalize(ts_code)
    if not glb or count <= 0:
        return []
    key = f"{glb}:idxd:{count}"
    hit = _bars_cache.get(key, 60.0)
    if hit is not None:
        return hit
    res = call("bars.get", glb, period="day", count=int(count))
    rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
    out: list[dict[str, Any]] = []
    for b in rows:
        t = getattr(b, "time", None)
        if not hasattr(t, "strftime"):
            continue
        try:
            out.append({
                "date8": t.strftime("%Y%m%d"),
                "o": float(b.open), "h": float(b.high),
                "l": float(b.low), "c": float(b.close),
                "amount": float(getattr(b, "amount", 0.0) or 0.0) or None,
            })
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda x: x["date8"])
    _bars_cache.put(key, out)
    return out


def stock_aux(glb: str) -> dict[str, Any]:
    """盘口辅助数据：avg5（手）/ circ（股）/ 涨跌停价。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "stock_aux",
        glb,
        default={"avg5": None, "circ": None, "limit_up": None, "limit_down": None},
    )
    if hit_sim:
        return sim_val
    key = f"{glb}:aux"

    def _load() -> dict[str, Any]:
        out: dict[str, Any] = {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
        today = None
        try:
            rows = daily_bars(glb, 8)
            for b in reversed(rows):
                t = getattr(b, "time", None)
                if hasattr(t, "strftime"):
                    today = t.strftime("%Y%m%d")
                    break
            vols = []
            for b in rows:
                t = getattr(b, "time", None)
                d = t.strftime("%Y%m%d") if hasattr(t, "strftime") else ""
                v = getattr(b, "volume_lots", None)
                if v and today and d < today:
                    vols.append(float(v))
            if len(vols) >= 5:
                out["avg5"] = sum(vols[-5:]) / 5.0
        except Exception:  # noqa: BLE001
            today = None
        try:
            prof = call("helpers.stock_profile_table", [glb])
            rows = getattr(prof, "rows", None) or ()
            if rows:
                out["circ"] = getattr(rows[0], "circulating_shares", None)
        except Exception:  # noqa: BLE001
            pass
        try:
            day = today
            if not day:
                rows = daily_bars(glb, 2)
                if rows:
                    t = getattr(rows[-1], "time", None)
                    day = t.strftime("%Y%m%d") if hasattr(t, "strftime") else None
            lim = call("helpers.daily_price_limits", [glb], trade_date=day) if day else None
            rows2 = getattr(lim, "rows", None) or ()
            if rows2:
                out["limit_up"] = getattr(rows2[0], "limit_up_price", None)
                out["limit_down"] = getattr(rows2[0], "limit_down_price", None)
        except Exception:  # noqa: BLE001
            pass
        return out

    return _aux_cache.get_or_load(key, 60.0, _load)


def minute_bars_history(glb: str, date8: str) -> list[dict[str, Any]]:
    """指定交易日的历史分时（eltdx `minutes.history`）→ [{t,o,h,l,c,v,amount,pc}]。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "minute_bars_history", glb, default=[], date8=date8
    )
    if hit_sim:
        return sim_val
    d8 = "".join(ch for ch in str(date8 or "") if ch.isdigit())[:8]
    if len(d8) != 8:
        return []
    key = f"{glb}:hist:{d8}"
    hit = _bars_cache.get(key, 120.0)
    if hit is not None:
        return hit
    try:
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        res = call("minutes.history", glb, iso)
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for pt in (getattr(res, "points", None) or []):
        tl = str(getattr(pt, "time_label", "") or "")[:5]
        if len(tl) != 5 or tl[2] != ":":
            continue
        try:
            price = float(getattr(pt, "price", 0) or 0)
            vol_lots = float(getattr(pt, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        v_shares = vol_lots * 100.0
        out.append({
            "t": f"{d8} {tl}", "o": price, "h": price, "l": price, "c": price,
            "v": round(v_shares, 2), "amount": round(price * v_shares, 2),
        })
    try:
        pc = getattr(res, "prev_close", None)
        pc = float(pc) if pc else None
    except (TypeError, ValueError):
        pc = None
    if pc is not None and pc > 0:
        for b in out:
            b["pc"] = pc
    if out:
        _bars_cache.put(key, out)
    return out


def _bars_page(glb: str, period: str, count: int) -> list[Any]:
    """按 start 偏移翻页取 K 线（单次上限 ≤ 800）。"""
    out: list[Any] = []
    offset = 0
    remaining = count
    while remaining > 0:
        take = min(BARS_PAGE, remaining)
        res = call("bars.get", glb, period=period, start=offset, count=take)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        if not rows:
            break
        out.extend(rows)
        offset += take
        remaining -= take
        if len(rows) < take:
            break
    return out


def minute_bars_days(glb: str, days: int = 5) -> dict[str, list[Any]]:
    """最近 N 个交易日的分时，按 `YYYYMMDD` 分组（组内升序）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "minute_bars_days", glb, default={}, days=days
    )
    if hit_sim:
        return sim_val
    days = max(1, min(10, int(days)))
    key = f"{glb}:md:{days}"

    def _load() -> dict[str, list[Any]] | None:
        rows = _bars_page(glb, "1m", int(days * 241 * 1.2))
        out: dict[str, list[Any]] = {}
        for b in rows:
            t = getattr(b, "time", None)
            if not hasattr(t, "strftime"):
                continue
            out.setdefault(t.strftime("%Y%m%d"), []).append(b)
        for d in out:
            out[d].sort(key=lambda b: getattr(b, "time", None))
        keep = sorted(out)[-days:]
        out = {d: out[d] for d in keep}
        return out or None

    return _bars_cache.get_or_load(key, 60.0, _load) or {}


XDXR_CATEGORY = {
    1: "除权除息", 2: "送配股上市", 3: "非流通股上市", 4: "未知", 5: "股本变化",
    6: "增发新股", 7: "股份回购", 8: "增发新股上市", 9: "转配股上市",
    10: "可转债上市", 11: "扩缩股", 12: "非流通股缩股", 13: "送认购权证", 14: "送认沽权证",
}
_XDXR_DIVIDEND_CATEGORY = 1
_INDEX_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (("SH", ("000",)), ("SZ", ("399",)))
_INDEX_BARE_PREFIX: tuple[str, ...] = ("880", "881")


def _tdx_market(ts_code: str) -> int | None:
    """ts_code → 市场（1=沪, 0=深）；不支持的段返回 None。"""
    c = str(ts_code or "").split(".")[0]
    if c.startswith("920"):
        return None
    if c.startswith(("60", "68", "9", "5")):
        return 1
    if c.startswith(("00", "30", "12", "15", "16", "18", "20", "39")):
        return 0
    return None


def _is_index(ts_code: str) -> bool:
    """是否指数码（带后缀判据，避免误判 000001.SZ）。"""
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
    """eltdx CapitalChangeRecord → 事件 dict；日期非法 → None。"""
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


def xdxr(ts_code: str) -> list[dict[str, Any]]:
    """除权除息事件列表（按日期升序）；指数返回 `[]`。"""
    hit_sim, sim_val = _sim_quotes_dispatch("xdxr", ts_code, default=[])
    if hit_sim:
        return sim_val
    if _is_index(ts_code):
        return []
    market = _tdx_market(ts_code)
    raw = str(ts_code or "").split(".")[0]
    if market is None or not raw:
        return []
    glb = ("sh" if market == 1 else "sz") + raw
    key = "%s:%s" % (glb, time.strftime("%Y%m%d"))
    hit = _xdxr_cache.get(key, 12 * 3600.0)
    if hit is not None:
        return list(hit)
    block = call("corporate.capital_changes", glb)
    recs = list(getattr(block, "records", None) or ()) if block is not None else []
    out: list[dict[str, Any]] = []
    for rec in recs:
        ev = _xdxr_event(rec)
        if ev is not None:
            out.append(ev)
    out.sort(key=lambda e: e["date"])
    if out:
        _xdxr_cache.put(key, out)
    return out


def free_float(glb: str) -> float | None:
    """自由流通股本（tdx_stats `daily_share_capital.free_float_shares`）；异常熔断避免重复阻塞。"""
    hit_sim, sim_val = _sim_quotes_dispatch("free_float", glb, default=None)
    if hit_sim:
        return sim_val
    global _FF_FAIL_UNTIL
    g = normalize(glb)
    if not g:
        return None
    hit = _ff_cache.get(g, _FF_TTL_S)
    if hit is not None:
        return float(hit)
    if time.monotonic() < _FF_FAIL_UNTIL:
        return None

    def _load() -> float | None:
        global _FF_FAIL_UNTIL
        with _LOCK:
            if time.monotonic() < _FF_FAIL_UNTIL:
                return None
            for attempt in (0, 1):
                cli = _client()
                if cli is None:
                    return None
                try:
                    res = cli.helpers.daily_share_capital([g])
                except Exception as exc:  # noqa: BLE001
                    if type(exc).__name__ == "ResourceFormatError":
                        _FF_FAIL_UNTIL = time.monotonic() + _FF_FAIL_COOLDOWN_S
                        logger.warning(
                            "quotes.free_float circuit-broken %ds on %s: %s",
                            int(_FF_FAIL_COOLDOWN_S),
                            type(exc).__name__,
                            exc,
                        )
                        return None
                    if attempt == 1:
                        return None
                    _drop_client()
                    continue
                rows = list(getattr(res, "rows", None) or ()) if res is not None else []
                matched: float | None = None
                for row in rows:
                    fc = getattr(row, "full_code", None)
                    ff_raw = getattr(row, "free_float_shares", None)
                    try:
                        ff = float(ff_raw) if ff_raw else 0.0
                    except (TypeError, ValueError):
                        ff = 0.0
                    if ff > 0:
                        fc_norm = str(fc).lower() if fc else ""
                        if fc_norm:
                            _ff_cache.put(fc_norm, ff)
                        if fc_norm == g or (len(rows) == 1 and matched is None):
                            matched = ff
                return matched
            return None

    return _ff_cache.get_or_load(g, _FF_TTL_S, _load)


def order_metrics(glb: str) -> dict[str, float | None]:
    """日线 ATR14 / MA5（回放态委派 `sim.quotes`，实盘态走原实现）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "order_metrics", glb, default={"atr14": None, "ma5": None}
    )
    if hit_sim:
        return sim_val
    return _order_metrics_live(glb)


def order_quote(ts_code: str) -> dict[str, Any]:
    """下单用行情快照（回放态委派 `sim.quotes`，实盘态走原实现）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("order_quote", ts_code, default={})
    if hit_sim:
        return sim_val
    return _order_quote_live(ts_code)


def global_ex_ticks(*args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
    """国际指数外盘实时行情（回放态禁连外盘，委派 `sim.quotes` 或返 `{}`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("global_ex_ticks", *args, default={}, **kwargs)
    if hit_sim:
        return sim_val
    return _global_ex_ticks_live(*args, **kwargs)


def global_ex_kline(
    code: str,
    *,
    period: str = "d",
    count: int = 240,
    start: int = 0,
    timeout: float = 5.0,
    client_factory: Any = None,
) -> dict[str, Any]:
    """外盘 7 周期 K 线（回放态默认安全封存不连 7727，委派 `sim.quotes` 或返空）。"""
    spec = resolve_global_index(code)
    sealed_default: dict[str, Any] = {
        "ok": False,
        "code": spec["code"] if spec else str(code or "").strip(),
        "ex_code": spec["ex_code"] if spec else "",
        "name": spec["name"] if spec else "",
        "period": str(period or "d").strip().lower() or "d",
        "bars": [],
        "float_shares": None,
    }
    hit_sim, sim_val = _sim_quotes_dispatch(
        "global_ex_kline",
        code,
        default=sealed_default,
        period=period,
        count=count,
        start=start,
        timeout=timeout,
        client_factory=client_factory,
    )
    if hit_sim:
        return sim_val
    return _global_ex_kline_live(
        code,
        period=period,
        count=count,
        start=start,
        timeout=timeout,
        client_factory=client_factory,
    )


def global_ex_intraday(
    code: str,
    *,
    query_date: Any = None,
    timeout: float = 5.0,
    client_factory: Any = None,
) -> dict[str, Any]:
    """外盘单日/历史分时（回放态默认安全封存不连 7727，委派 `sim.quotes` 或返空）。"""
    spec = resolve_global_index(code)
    sealed_default: dict[str, Any] = {
        "ok": False,
        "code": spec["code"] if spec else str(code or "").strip(),
        "ex_code": spec["ex_code"] if spec else "",
        "name": spec["name"] if spec else "",
        "date": "",
        "prev_close": None,
        "last_price": None,
        "slots": [],
        "points": [],
    }
    hit_sim, sim_val = _sim_quotes_dispatch(
        "global_ex_intraday",
        code,
        default=sealed_default,
        query_date=query_date,
        timeout=timeout,
        client_factory=client_factory,
    )
    if hit_sim:
        return sim_val
    return _global_ex_intraday_live(
        code,
        query_date=query_date,
        timeout=timeout,
        client_factory=client_factory,
    )


def global_ex_quote(
    codes: Any,
    *,
    timeout: float = 4.0,
    client_factory: Any = None,
) -> dict[str, dict[str, Any]]:
    """外盘批量报价（回放态默认安全封存不连 7727，委派 `sim.quotes` 或返 `{}`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "global_ex_quote",
        codes,
        default={},
        timeout=timeout,
        client_factory=client_factory,
    )
    if hit_sim:
        return sim_val
    return _global_ex_quote_live(
        codes,
        timeout=timeout,
        client_factory=client_factory,
    )


def warm_global_catalog(
    *,
    blocking: bool = False,
    client_factory: Any = None,
) -> int:
    """外盘全量标的目录预热（回放态物理封存不连 7727，委派 `sim.quotes` 或返回 `0`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "warm_global_catalog",
        default=0,
        blocking=blocking,
        client_factory=client_factory,
    )
    if hit_sim:
        return int(sim_val or 0)
    return _warm_global_catalog_live(
        blocking=blocking,
        client_factory=client_factory,
    )


def search_global_symbols(
    q: str,
    *,
    limit: int = 12,
    client_factory: Any = None,
) -> list[dict[str, Any]]:
    """全域外盘美股/港股/指数检索（回放态默认返回 `[]`，防现代新股泄露进历史回放）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "search_global_symbols",
        q,
        default=[],
        limit=limit,
        client_factory=client_factory,
    )
    if hit_sim:
        return sim_val
    return _search_global_symbols_live(
        q,
        limit=limit,
        client_factory=client_factory,
    )


def f10_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """F10 实时网关调用（回放态禁连外部 F10，委派 `sim.quotes` 或返 `None`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "f10_call", fn_name, *args, default=None, **kwargs
    )
    if hit_sim:
        return sim_val
    return _f10_call_live(fn_name, *args, **kwargs)


_f10_call = f10_call


def f10_b1_flow(glb: str) -> dict[str, Any]:
    """资金流三件（回放态委派 `sim.quotes` 或返 `{}`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("f10_b1_flow", glb, default={})
    if hit_sim:
        return sim_val
    return _f10_b1_flow_live(glb)


def f10_b1_finance(glb: str) -> dict[str, Any]:
    """股东户数/上市日（回放态禁透未来财报，委派 `sim.quotes` 或返 `{}`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("f10_b1_finance", glb, default={})
    if hit_sim:
        return sim_val
    return _f10_b1_finance_live(glb)


def money_flow_daily(code: str) -> list[dict[str, Any]]:
    """单标的最近 5 日资金流（回放态委派 `sim.quotes` 或返 `[]`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch("money_flow_daily", code, default=[])
    if hit_sim:
        return sim_val
    return _money_flow_daily_live(code)


def ths_index_weekly(code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
    """THS 指数原生周线（回放态禁连外网 MCP，委派 `sim.quotes` 或返 `None`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "ths_index_weekly", code, start8, default=None, end8=end8
    )
    if hit_sim:
        return sim_val
    return _ths_index_weekly_live(code, start8, end8=end8)


def http_get_text(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = 6.0,
    use_proxy: bool = True,
    encoding: str = "utf-8",
) -> tuple[int, str]:
    """受控只读 HTTP GET（回放态禁发外网请求，委派 `sim.quotes` 或返 `(503, '')`）。"""
    hit_sim, sim_val = _sim_quotes_dispatch(
        "http_get_text",
        url,
        default=(503, ""),
        headers=headers,
        timeout=timeout,
        use_proxy=use_proxy,
        encoding=encoding,
    )
    if hit_sim:
        return sim_val
    return _http_get_text_live(
        url, headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding
    )


from .live_quotes import (
    live_indices,
    live_quote,
    live_quotes_map,
    live_reset,
    live_snapshot,
    live_status,
)


def reset() -> None:
    """测试用：清缓存并丢弃连接。"""
    global _FF_FAIL_UNTIL
    _depth_cache.clear()
    _ticks_cache.clear()
    _bars_cache.clear()
    _aux_cache.clear()
    _order_metrics_cache.clear()
    _xdxr_cache.clear()
    _ff_cache.clear()
    _FF_FAIL_UNTIL = 0.0
    _B1_FLOW_CACHE.clear()
    _B1_FIN_CACHE.clear()
    _reset_ex_cache()
    live_reset()
    with _LOCK:
        _drop_client()
    _drop_hist_client()
    with _F10_LOCK:
        _F10_CLIENT["cli"] = None
        _F10_ENDPOINT.clear()
