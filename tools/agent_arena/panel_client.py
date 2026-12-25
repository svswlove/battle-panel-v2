# -*- coding: utf-8 -*-
"""tools/agent_arena/panel_client.py · :8810 本地 HTTP 桥接、短缓存、时序升序归一与新鲜度守门。"""
from __future__ import annotations

import copy, re, threading, time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from tools.agent_arena import auction_ops as _auc_ops, market_overview_ops as _mkt_ops
from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.wake_context_pack import format_daily_bars_compact
from tools.agent_arena.style_profiles import (
    DEFAULT_DAILY_BARS,
    MAX_DAILY_BARS,
    MAX_NEWS_LIMIT,
    MAX_TICKS_LIMIT,
)

DEFAULT_PANEL_URL = "http://127.0.0.1:8810"
DEFAULT_CACHE_TTL_S = 4.0
_SESSION_CLOCK_LOCK = threading.Lock()
_SESSION_CLOCKS: dict[str, str] = {}


def _fmt_clock_tag(sim_date: Any = "", sim_time: Any = "") -> str:
    d8 = "".join(ch for ch in str(sim_date or "") if ch.isdigit())[:8]
    tm = str(sim_time or "").strip()
    return f"{d8}@{tm}" if (d8 or tm) else ""


def register_session_clock(sim_session: str | None, sim_date: Any = "", sim_time: Any = "") -> None:
    if (sid := str(sim_session or "").strip()) and (tag := _fmt_clock_tag(sim_date, sim_time)):
        with _SESSION_CLOCK_LOCK:
            _SESSION_CLOCKS[sid] = tag


def clear_session_clock(sim_session: str | None) -> None:
    if sid := str(sim_session or "").strip():
        with _SESSION_CLOCK_LOCK:
            _SESSION_CLOCKS.pop(sid, None)


def sanitize_http_base(raw: Any, fallback: str) -> str:
    """校验 bootstrap 传入的 http_base：仅接受合法 http/https URL，非法则回退默认。"""
    val = str(raw or "").strip().rstrip("/")
    if not val:
        return fallback
    if len(val) > 200 or any(ch.isspace() or ch in "\\\"'<>" for ch in val):
        return fallback
    try:
        parts = urlsplit(val)
    except ValueError:
        return fallback
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.password or parts.query or parts.fragment:
        return fallback
    return val

_TIME_KEYS_DEFAULT: tuple[str, ...] = ("source_ts", "ts", "date", "trade_date", "rq", "t", "time", "day_index")


def normalize_ts_code(raw: str | None) -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if "." in s:
        return s if re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", s) else ""
    if m_pref := re.fullmatch(r"(SH|SZ|BJ)(\d{6})", s):
        return f"{m_pref.group(2)}.{m_pref.group(1)}"
    digits = re.sub(r"\D", "", s)
    if len(digits) != 6:
        return ""
    if digits.startswith(("6", "9", "5")):
        return f"{digits}.SH"
    if digits.startswith(("0", "2", "3", "1")):
        return f"{digits}.SZ"
    if digits.startswith(("4", "8", "92")):
        return f"{digits}.BJ"
    return f"{digits}.SH"


def code6_of(raw: str | None) -> str:
    ts = normalize_ts_code(raw)
    return ts.split(".")[0] if ts else ""


def _sort_key_for_row(row: dict[str, Any], time_keys: tuple[str, ...], idx: int) -> tuple[int, Any, str, int]:
    for k in time_keys:
        if k in row and row[k] not in (None, ""):
            val = row[k]
            if isinstance(val, (int, float)):
                return (0, float(val), str(val), idx)
            s = str(val).strip()
            if k in ("date", "trade_date", "rq") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
                return (1, s.replace("-", ""), s, idx)
            return (1, s, s, idx)
    return (2, idx, str(idx), idx)


def _label_for_row(row: dict[str, Any], time_keys: tuple[str, ...]) -> str:
    if row.get("time_label"):
        return str(row["time_label"])
    for k in ("date", "trade_date", "rq", "t", "time", "day_label", "ts"):
        if row.get(k) not in (None, ""):
            return str(row[k])
    for k in time_keys:
        if row.get(k) not in (None, ""):
            return str(row[k])
    return ""


def normalize_time_series(
    rows: list[Any] | None,
    *,
    time_keys: tuple[str, ...] = _TIME_KEYS_DEFAULT,
    limit: int | None = None,
) -> dict[str, Any]:
    """强制将任意时序列表按旧→新升序排列，补充显式 time_label 与 latest 汇总对象。"""
    raw_list = [copy.deepcopy(r) for r in (rows or []) if isinstance(r, dict)]
    indexed = [(_sort_key_for_row(r, time_keys, i), r) for i, r in enumerate(raw_list)]
    indexed.sort(key=lambda pair: pair[0])
    ordered = [r for _, r in indexed]
    if limit is not None and limit > 0 and len(ordered) > limit:
        ordered = ordered[-int(limit):]
    for item in ordered:
        lbl = _label_for_row(item, time_keys)
        if lbl and "time_label" not in item:
            item["time_label"] = lbl
    return {
        "order": "ascending_old_to_new",
        "count": len(ordered),
        "items": ordered,
        "latest": copy.deepcopy(ordered[-1]) if ordered else None,
    }


def _infer_quote_fresh(q5: dict[str, Any], *, sim_date: str | None = None, now_dt: datetime | None = None) -> tuple[bool, str]:
    """盘口新鲜度判定；回放态（sim_date 非空或 source=sim:replay）与模拟日比对，不拿现实日期判旧。"""
    if not isinstance(q5, dict) or not q5.get("last"):
        return False, "quote_unavailable"
    if "fresh" in q5:
        ok = bool(q5["fresh"])
        return ok, "explicit_fresh" if ok else "explicit_stale"
    if q5.get("ok") is False:
        return False, "quote_not_ok"
    src = str(q5.get("source") or "").lower()
    if "is_live" in q5 and not bool(q5.get("is_live")): return False, "quote_not_live"
    if any(k in src for k in ("fallback", "cached", "stale")): return False, "local_daily_fallback" if "fallback" in src else "cached_or_stale_quote"
    stats = q5.get("stats") if isinstance(q5.get("stats"), dict) else {}
    pre_c = q5.get("pre_close") or q5.get("prev_close")
    vol = q5.get("volume") if q5.get("volume") is not None else (stats.get("total_vol") if stats.get("total_vol") is not None else stats.get("now_vol"))
    if pre_c and abs(float(q5["last"]) - float(pre_c)) < 1e-6 and not (vol and float(vol) > 0):
        return False, "prev_close_placeholder"
    if q5.get("quote_time") or q5.get("asks") or q5.get("bids"):
        asof_d8 = "".join(ch for ch in str(q5.get("asof") or "") if ch.isdigit())[:8]
        sim_d8 = "".join(ch for ch in str(sim_date or "") if ch.isdigit())[:8]
        if sim_d8:
            if asof_d8 and asof_d8 < sim_d8:
                return False, "stale_quote_date"
            return True, "replay_quote_date"
        if "sim:replay" in src:
            return True, "replay_quote"
        _now = now_dt or datetime.now(timezone(timedelta(hours=8)))
        if asof_d8 and asof_d8 < _now.strftime("%Y%m%d"):
            return False, "stale_quote_date"
        return True, "live_or_cached_depth"
    return False, "missing_depth_and_quote_time"


def _normalize_dojo_view(view: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(view) if isinstance(view, dict) else {}
    if isinstance(out.get("bars"), list):
        norm = normalize_time_series(out["bars"], time_keys=("day_index", "trade_date", "time", "t"))
        out["bars"] = norm["items"]
        out["bars_order"] = norm["order"]
        out["latest_bar"] = norm["latest"]
    if isinstance(out.get("candidates"), list):
        for cand in out["candidates"]:
            if isinstance(cand, dict) and isinstance(cand.get("mini_bars"), list):
                mn = normalize_time_series(cand["mini_bars"], time_keys=("day_index", "day_label"))
                cand["mini_bars"] = mn["items"]
                cand["latest_bar"] = mn["latest"]
    return out


class PanelClient:
    """以普通本机 HTTP 客户端访问 panel-v2 (:8810)，带共享 TTL 缓存。"""

    def __init__(
        self,
        base_url: str = DEFAULT_PANEL_URL,
        *,
        cache_ttl_s: float = DEFAULT_CACHE_TTL_S,
        timeout_s: float = 12.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = str(base_url or DEFAULT_PANEL_URL).rstrip("/")
        self.cache_ttl_s = max(0.0, float(cache_ttl_s))
        self._owns_client = http_client is None
        self._client = http_client or httpx.Client(base_url=self.base_url, timeout=timeout_s, trust_env=False)
        self._cache_lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    def set_session_clock(self, sim_session: str | None, sim_date: Any = "", sim_time: Any = "") -> None:
        register_session_clock(sim_session, sim_date, sim_time)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def clear_cache(self) -> None:
        with self._cache_lock:
            self._cache.clear()

    def invalidate_session_cache(self, sim_session: str | None) -> None:
        sid = str(sim_session or "").strip()
        if not sid:
            return
        prefix = f"{sid}|"
        clear_session_clock(sid)
        with self._cache_lock:
            for k in [k for k in self._cache if k.startswith(prefix)]:
                self._cache.pop(k, None)

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        use_cache: bool = False,
        allow_404: bool = False,
        sim_session: str | None = None,
        cache_tag: str = "",
        timeout_s: float | None = None,
    ) -> Any:
        clean_params = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        sid = str(sim_session or "").strip()
        scope = sid or "live"
        tag = str(cache_tag or "").strip()
        clk = ""
        if sid and use_cache:
            with _SESSION_CLOCK_LOCK:
                clk = _SESSION_CLOCKS.get(sid, "")
        eff_tag = "" if (clk and tag == clk) else tag
        cache_key = f"{scope}|{clk + '|' if clk else ''}{eff_tag + '|' if eff_tag else ''}{method}:{path}?{urlencode(sorted(clean_params.items()))}" if use_cache else ""
        if use_cache and self.cache_ttl_s > 0:
            now_m = time.monotonic()
            with self._cache_lock:
                hit = self._cache.get(cache_key)
                if hit is not None and (now_m - hit[0]) < self.cache_ttl_s:
                    return copy.deepcopy(hit[1])
        headers = {"X-Sim-Session": sid} if sid else None
        req_kw: dict[str, Any] = {"params": clean_params or None, "json": json_body, "headers": headers}
        if timeout_s is not None:
            req_kw["timeout"] = float(timeout_s)
        try:
            resp = self._client.request(method, path, **req_kw)
        except httpx.HTTPError as exc:
            raise ArenaError(
                f"无法连接 panel-v2 ({self.base_url}{path}): {type(exc).__name__}: {exc}",
                status_code=503,
                error_code="panel_unreachable",
            ) from None
        if allow_404 and resp.status_code == 404:
            return None
        try:
            data = resp.json()
        except ValueError:
            data = {"detail": resp.text[:300]}
        if resp.status_code >= 400:
            detail = data.get("detail") if isinstance(data, dict) else str(data)
            raise ArenaError(
                f"panel-v2 返回 {resp.status_code} ({path}): {detail}",
                status_code=resp.status_code,
                error_code="panel_http_error",
                details={"panel_path": path, "panel_status": resp.status_code},
            )
        if use_cache and self.cache_ttl_s > 0:
            with self._cache_lock:
                if len(self._cache) > 256:
                    self._cache.clear()
                self._cache[cache_key] = (time.monotonic(), copy.deepcopy(data))
        return data

    _request_json = request_json

    def _get_optional(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        use_cache: bool = True,
        sim_session: str | None = None,
        cache_tag: str = "",
    ) -> dict[str, Any]:
        try:
            res = self.request_json("GET", path, params=params, use_cache=use_cache, sim_session=sim_session, cache_tag=cache_tag)
            return res if isinstance(res, dict) else {"data": res}
        except ArenaError as exc:
            return {"_error": str(exc), "_status": exc.status_code}

    # ------------------------------------------------------------ 只读情报端点

    def get_market_overview(
        self, *, sim_session: str | None = None, compact: bool = True, sections: list[str] | None = None, sim_day: str = "", sim_time: str = "",
    ) -> dict[str, Any]:
        if sim_session and (sim_day or sim_time):
            self.set_session_clock(sim_session, sim_day, sim_time)
        eff_day = f"{sim_day}@{sim_time}".strip("@") if sim_time else sim_day
        return _mkt_ops.build_market_overview(
            self, sim_session=sim_session, compact=compact, sections=sections, sim_day=eff_day,
            normalize_series_fn=normalize_time_series,
        )

    def get_sector_leaders(
        self, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None, style_profile: str = "balanced",
        sim_session: str | None = None, compact: bool = True, sim_date: str = "", sim_time: str = "",
    ) -> dict[str, Any]:
        if sim_session and (sim_date or sim_time):
            self.set_session_clock(sim_session, sim_date, sim_time)
        return _mkt_ops.build_sector_leaders(
            self, level=level, top_n=top_n, sector_code=sector_code, style_profile=style_profile,
            sim_session=sim_session, compact=compact, sim_date=sim_date, sim_time=sim_time,
            normalize_series_fn=normalize_time_series,
        )

    def get_stock_brief(self, ts_code: str, *, daily_limit: int = DEFAULT_DAILY_BARS, include_news: bool = False, style_profile: str = "balanced", sim_session: str | None = None, compact: bool = True, sections: list[str] | None = None, max_trade_date: str = "", max_source_ts: int = 0, sim_date: str = "", sim_time: str = "", now_dt: datetime | None = None) -> dict[str, Any]:
        ts = normalize_ts_code(ts_code)
        if not ts:
            raise ArenaValidationError(f"非法证券代码: {ts_code!r}")
        if sim_session and (sim_date or sim_time):
            self.set_session_clock(sim_session, sim_date, sim_time)
        req_dl = DEFAULT_DAILY_BARS if daily_limit is None else int(daily_limit)
        lim = max(5, min(MAX_DAILY_BARS, req_dl))
        want = {("bars" if s == "daily_bars" else ("quote5" if s == "quote" else s)) for raw in (sections or []) if (s := str(raw).strip().lower())}
        do_bars = not want or "bars" in want
        do_q5 = not want or "quote5" in want
        do_chips = (not compact and not want) or "chips" in want
        do_f10 = not want or "f10" in want
        do_news = (include_news and not want and not compact) or ("news" in want) or (include_news and compact and not want)

        bars_doc = self._get_optional(f"/api/p/kline/bars/{ts}", params={"limit": lim, "adjust": "qfq"}, use_cache=True, sim_session=sim_session) if do_bars else {}
        q5_doc = self._get_optional(f"/api/p/kline/quote5/{ts}", use_cache=True, sim_session=sim_session) if do_q5 else {}
        chips_doc = self._get_optional(f"/api/p/kline/volume_profile/{ts}", use_cache=True, sim_session=sim_session) if do_chips else {"_skipped": True}
        f10_doc = self._get_optional(f"/api/f10_brief/{ts}", use_cache=True, sim_session=sim_session) if do_f10 else {"_skipped": True}
        news_series: dict[str, Any] = {"order": "ascending_old_to_new", "count": 0, "items": [], "latest": None}
        if do_news:
            n_lim = 3 if compact else 8
            n_params: dict[str, Any] = {"code": code6_of(ts), "limit": n_lim}
            if max_trade_date:
                n_params["date"] = max_trade_date
            news_doc = self._get_optional("/api/p/news/list", params=n_params, use_cache=True, sim_session=sim_session)
            n_rows = [
                r for r in (news_doc.get("rows") if isinstance(news_doc.get("rows"), list) else [])
                if isinstance(r, dict)
                and (not max_trade_date or (bool(rd := str(r.get("trade_date") or "").replace("-", "")[:8]) and rd <= max_trade_date))
                and (max_source_ts == 0 or (max_source_ts > 0 and r.get("source_ts") not in (None, "") and int(r["source_ts"]) <= max_source_ts))
            ]
            news_series = normalize_time_series(n_rows, limit=n_lim)

        cur_sh = now_dt or datetime.now(timezone(timedelta(hours=8)))
        today_d8, cur_hm = cur_sh.strftime("%Y%m%d"), cur_sh.strftime("%H:%M")
        raw_bars = bars_doc.get("bars") if isinstance(bars_doc.get("bars"), list) else []
        if sim_session is None and raw_bars and cur_sh.weekday() < 5 and cur_hm < "09:30":
            def _is_preopen_zero_bar(b: Any) -> bool:
                if not isinstance(b, dict):
                    return False
                bd8 = "".join(ch for ch in str(b.get("date") or b.get("trade_date") or b.get("rq") or b.get("time") or "") if ch.isdigit())[:8]
                if not bd8 or bd8 < today_d8:
                    return False
                v_raw = b.get("volume") if b.get("volume") is not None else b.get("vol")
                try:
                    return float(v_raw or 0.0) <= 0.0
                except (TypeError, ValueError):
                    return False
            raw_bars = [b for b in raw_bars if not _is_preopen_zero_bar(b)]
        bars_series = normalize_time_series(raw_bars, limit=lim)
        fresh, fresh_reason = _infer_quote_fresh(q5_doc, sim_date=sim_date or None, now_dt=cur_sh) if do_q5 else (False, "skipped")
        if fresh and sim_session is None and isinstance(q5_doc, dict) and "fresh" not in q5_doc:
            _hm = cur_sh.hour * 60 + cur_sh.minute
            if cur_sh.weekday() >= 5 or not ((555 <= _hm <= 695) or (775 <= _hm <= 905)): fresh, fresh_reason = False, "off_hours_cached_quote"
        qt_match = re.search(r"(\d{2}:\d{2})", str(q5_doc.get("quote_time") or "")) if isinstance(q5_doc, dict) else None
        qt_hm = qt_match.group(1) if qt_match else (cur_hm if (sim_session is None and cur_sh.weekday() < 5) else "")
        is_breadth_idx = ts in _auc_ops.BREADTH_INDEX_CODES
        is_auction_breadth = bool(sim_session is None and do_q5 and is_breadth_idx and ("09:15" <= qt_hm < "09:30"))
        if is_auction_breadth:
            fresh, fresh_reason = False, "auction_breadth_unsettled"
        if is_breadth_idx and do_q5:
            quote_view = _auc_ops.format_breadth_index_quote(
                ts, q5_doc if isinstance(q5_doc, dict) else {}, bars_series,
                is_auction_breadth=is_auction_breadth, fresh=fresh, fresh_reason=fresh_reason,
                cur_sh=cur_sh, sim_date=sim_date,
            )
        else:
            quote_view = {
                "ts_code": ts, "last": None if is_auction_breadth else q5_doc.get("last"), "pre_close": q5_doc.get("pre_close"),
                "change_pct": None if is_auction_breadth else q5_doc.get("change_pct"),
                "high": None if is_auction_breadth else q5_doc.get("high"),
                "low": None if is_auction_breadth else q5_doc.get("low"),
                "limit_up": q5_doc.get("limit_up"), "limit_down": q5_doc.get("limit_down"),
                "quote_time": q5_doc.get("quote_time"), "asof": q5_doc.get("asof"),
                "asks": (q5_doc.get("asks") or [])[: (3 if compact else 5)],
                "bids": (q5_doc.get("bids") or [])[: (3 if compact else 5)],
                "stats": q5_doc.get("stats") or {},
                "ticks": [] if compact else (q5_doc.get("ticks") or [])[:MAX_TICKS_LIMIT],
                "fresh": fresh, "freshness_reason": fresh_reason,
            }
        sections_viewed = [s for s, flag in (("bars", do_bars), ("quote5", do_q5)) if flag]
        if do_f10 and not f10_doc.get("_error"):
            sections_viewed.append("f10")
        if do_chips and not chips_doc.get("_error"):
            sections_viewed.append("chips")
        if do_news:
            sections_viewed.append("news")
        f10_out = {k: f10_doc.get(k) for k in ("code", "asof", "sector", "pe_ttm", "pb_mrq", "roe", "total_mcap", "float_mcap") if k in f10_doc} if (compact and isinstance(f10_doc, dict)) else f10_doc
        out: dict[str, Any] = {
            "ok": True, "ts_code": ts, "style_profile": style_profile, "sections_viewed": sections_viewed,
            "latest": {
                "ts_code": ts,
                "last": quote_view["last"] if quote_view["last"] is not None else (bars_series["latest"] or {}).get("close"),
                "change_pct": quote_view["change_pct"], "quote_time": quote_view["quote_time"], "fresh": fresh,
                "last_bar_date": (bars_series["latest"] or {}).get("time_label"),
                "pe_ttm": f10_doc.get("pe_ttm"), "pb_mrq": f10_doc.get("pb_mrq"),
            },
        }
        if compact:
            out["compact"] = True
        if is_breadth_idx:
            out["quote_kind"] = "breadth_index"
            if do_q5 and quote_view.get("breadth"):
                out["breadth"] = quote_view["breadth"]
        truncated = bool(do_bars and (lim < req_dl or len(raw_bars) > lim))
        if lim != req_dl:
            out["daily_limit_requested"], out["daily_limit_effective"], out["daily_limit_clamped"] = req_dl, lim, True
        if do_q5:
            out["quote"] = quote_view
        if do_bars:
            out["bars_truncated"] = truncated
            out["bars_vol_unit"] = str(bars_doc.get("vol_unit") or "shares")
            comp_bars = format_daily_bars_compact(bars_series)
            out["daily_bars"] = (
                {**comp_bars, "count": len(comp_bars["rows"]), "bars_truncated": truncated}
                if compact
                else {**bars_series, "cols": comp_bars["cols"], "rows": comp_bars["rows"], "bars_truncated": truncated}
            )
        if do_f10:
            out["f10"] = f10_out
        if do_chips:
            out["chips"] = {"asof": chips_doc.get("asof"), "total_v": chips_doc.get("total_v"), "max_v": chips_doc.get("max_v"), "buckets_count": len(chips_doc.get("buckets") or []) if isinstance(chips_doc.get("buckets"), list) else 0}
        if do_news:
            out["news"] = news_series
        return out

    def get_auction_snapshot(
        self, ts_codes: list[str], *, date: str = "", sim_session: str | None = None,
        sim_date: str = "", sim_time: str = "", now_dt: datetime | None = None,
    ) -> dict[str, Any]:
        return _auc_ops.build_auction_snapshot(
            self, ts_codes, normalize_code_fn=normalize_ts_code, date=date,
            sim_session=sim_session, sim_date=sim_date, sim_time=sim_time, now_dt=now_dt,
        )

    def get_news_brief(
        self,
        *,
        query: str = "",
        ts_code: str = "",
        limit: int = 15,
        style_profile: str = "balanced",
        sim_session: str | None = None,
        max_trade_date: str = "",
        max_source_ts: int = 0,
    ) -> dict[str, Any]:
        _ = style_profile
        lim = max(1, min(MAX_NEWS_LIMIT, int(limit or 15)))
        max_d8 = str(max_trade_date or "").replace("-", "")[:8]
        if str(ts_code or "").strip() and not normalize_ts_code(ts_code):
            raise ArenaValidationError(f"非法证券代码: {ts_code!r}", error_code="invalid_ts_code", details={"fix_hint": "请传合法 6 位 A 股代码或带 .SH/.SZ/.BJ 后缀代码。"})
        if ts_code or query:
            l_params: dict[str, Any] = {"q": query.strip(), "code": code6_of(ts_code), "limit": lim, "hide_noise": "true"}
            if max_d8:
                l_params["date"] = max_d8
            doc = self._get_optional("/api/p/news/list", params=l_params, use_cache=True, sim_session=sim_session)
        else:
            doc = self._get_optional("/api/p/news/latest", params={"limit": lim}, use_cache=True, sim_session=sim_session)
            if max_d8 and not doc.get("rows"):
                doc = self._get_optional("/api/p/news/list", params={"date": max_d8, "limit": lim, "hide_noise": "true"}, use_cache=True, sim_session=sim_session)
        rows = [] if max_source_ts < 0 else (doc.get("rows") if isinstance(doc.get("rows"), list) else [])
        compact = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            rd8 = str(r.get("trade_date") or "").replace("-", "")[:8]
            if max_d8 and (not rd8 or rd8 > max_d8):
                continue
            if max_source_ts > 0 and (r.get("source_ts") in (None, "") or int(r["source_ts"]) > max_source_ts):
                continue
            compact.append({
                "uid": r.get("uid"), "source_ts": r.get("source_ts"), "trade_date": r.get("trade_date"),
                "time_label": f"{r.get('trade_date') or ''} {r.get('time') or ''}".strip(),
                "grade": r.get("grade"), "source": r.get("source"),
                "title": r.get("title_show") or r.get("title") or "",
                "codes": r.get("codes") or [], "names": r.get("names") or [],
            })
        series = normalize_time_series(compact, time_keys=("source_ts", "time_label"), limit=lim)
        return {"ok": True, "query": query, "ts_code": normalize_ts_code(ts_code) if ts_code else "", "news": series, "latest": series["latest"]}

    # ------------------------------------------------------------ sim 宇宙 & 交易端点

    def ensure_live_universe(
        self, sim_uid: str, name: str, *, agent_id: str = "", initial_cash: float = 500000.0,
    ) -> dict[str, Any]:
        existing = self._request_json("GET", f"/api/p/sim/universe/{sim_uid}", allow_404=True)
        if isinstance(existing, dict) and isinstance(existing.get("universe"), dict):
            return existing["universe"]
        body = {"uid": sim_uid, "name": f"Arena·{name}", "mode": "live_paper", "initial_cash": float(initial_cash), "meta": {"arena_agent_id": agent_id} if agent_id else None, "set_active": False}
        created = self._request_json("POST", "/api/p/sim/universes", json_body=body)
        return created.get("universe") or created

    def get_universe_detail(self, sim_uid: str, *, sim_session: str | None = None, timeout_s: float | None = None) -> dict[str, Any]:
        return self.request_json("GET", f"/api/p/sim/universe/{sim_uid}", sim_session=sim_session, timeout_s=timeout_s)

    def preview_order(self, sim_uid: str, payload: dict[str, Any], *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/order/preview", json_body=payload, sim_session=sim_session)

    def place_order(self, sim_uid: str, payload: dict[str, Any], *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/order", json_body=payload, sim_session=sim_session)

    def cancel_order(self, sim_uid: str, order_id: str, *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/order/{order_id}/cancel", sim_session=sim_session)

    def record_pass(self, sim_uid: str, payload: dict[str, Any], *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/pass", json_body=payload, sim_session=sim_session)

    def add_cond_order(self, sim_uid: str, payload: dict[str, Any], *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/cond_order", json_body=payload, sim_session=sim_session)

    def cancel_cond_order(self, sim_uid: str, cond_id: str, *, sim_session: str | None = None) -> dict[str, Any]:
        return self.request_json("POST", f"/api/p/sim/universe/{sim_uid}/cond_order/{cond_id}/cancel", sim_session=sim_session)

    def delete_universe(self, sim_uid: str) -> dict[str, Any]:
        return self._request_json("POST", f"/api/p/sim/universe/{sim_uid}/delete")

    # ------------------------------------------------------------ Dojo 双盲端点

    def _dojo_call(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        res = self._request_json(method, path, **({"json_body": payload} if payload is not None else {}))
        return {**res, "session": _normalize_dojo_view(res["session"])} if (isinstance(res, dict) and isinstance(res.get("session"), dict)) else res

    def dojo_start(self, payload: dict[str, Any]) -> dict[str, Any]: return self._dojo_call("POST", "/api/p/sim/dojo/start", payload)
    def dojo_get(self, dojo_uid: str) -> dict[str, Any]: return self._dojo_call("GET", f"/api/p/sim/dojo/{dojo_uid}")
    def dojo_step(self, dojo_uid: str, payload: dict[str, Any]) -> dict[str, Any]: return self._dojo_call("POST", f"/api/p/sim/dojo/{dojo_uid}/step", payload)
    def dojo_order(self, dojo_uid: str, payload: dict[str, Any]) -> dict[str, Any]: return self._dojo_call("POST", f"/api/p/sim/dojo/{dojo_uid}/order", payload)
    def dojo_reveal(self, dojo_uid: str, payload: dict[str, Any] | None = None) -> dict[str, Any]: return self._dojo_call("POST", f"/api/p/sim/dojo/{dojo_uid}/reveal", payload or {})

    def get_seat_evolution(self, agent_id: str, *, scope: str = "live", window_days: int = 20, today_date: str = "") -> dict[str, Any]:
        params: dict[str, Any] = {"scope": scope, "window_days": int(window_days)}
        if today_date:
            params["today_date"] = today_date
        return self.request_json("GET", f"/api/p/agent_arena/seats/{agent_id}/evolution", params=params)
