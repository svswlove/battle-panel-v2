# -*- coding: utf-8 -*-
"""全市场财报与分红轻量增量事件探针（O(1) 触发 + 24~30 天错峰保底对账 + 异常安全降级分档 TTL）。"""
from __future__ import annotations

import gzip, json, math, re, ssl, time, urllib.parse, urllib.request, zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from tools._common import fmt_d10, now_str, read_json, ro_connect, safe_float, write_json_atomic

EM_DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
BASELINE_TTL_MIN = 24
BASELINE_TTL_SPAN = 7          # 24..30 天确定性哈希错峰保底对账（上限 30 天）
PROBE_LOOKBACK_DAYS = 35       # 35 天回看窗，覆盖 30 天保底周期并留 5 天重叠余量
PROBE_CACHE_TTL_S = 1800.0     # 同日短时重跑复用 30 分钟本地探针缓存
PAGE_SIZE = 500
MAX_MARKET_PAGES = 6           # 全市场 <=6 页（3000 条）直接翻完；高峰期超限自动切目标池分块查询
SCOPE_CHUNK_SIZE = 150
MAX_SCOPE_PAGES = 4
_QUARTER_ENDS = ("-03-31", "-06-30", "-09-30", "-12-31")
_SKIP_PROGRESS = ("不分配", "未通过", "停止实施", "取消")
_UA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://data.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
}
_SSL_CTX = ssl._create_unverified_context()
_DIRECT_OP = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_SSL_CTX))
_SYS_OP = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL_CTX))


def _stagger(key: str, span: int) -> int:
    return (zlib.crc32(key.encode("utf-8")) % span) if span > 1 else 0


def baseline_ttl_days(code6: str) -> int:
    """探针健康时的长周期保底对账 TTL：24~30 天确定性错峰。"""
    return BASELINE_TTL_MIN + _stagger(code6, BASELINE_TTL_SPAN)


def _parse_d10(s: Optional[str]) -> Optional[datetime]:
    d10 = fmt_d10(s) or str(s or "").strip()[:10]
    try:
        return datetime.strptime(d10, "%Y-%m-%d") if len(d10) == 10 else None
    except ValueError:
        return None


def _clamp_notice_d10(raw_d10: str, ref_d10: str, max_notice_d10: str) -> str:
    """过滤超过 +7d 的脏未来日期；晚间 T+1 预标公告日钳制到 ref_d10，杜绝跨日持续 > 死循环。"""
    if len(raw_d10) != 10 or raw_d10 > max_notice_d10:
        return ""
    return ref_d10 if raw_d10 > ref_d10 else raw_d10


def _parse_cash_plan(plan: str, pretax_bonus: Any = None) -> bool:
    if (b := safe_float(pretax_bonus)) is not None and b > 0:
        return True
    if not plan or "不分配" in plan or "不派" in plan:
        return False
    m = re.search(r"派\s*([\d.]+)\s*元", plan)
    return bool(m and (v := safe_float(m.group(1))) is not None and v > 0)


def is_lagging_settled_rq(ref_iso: Optional[str], latest_rq: Optional[str]) -> bool:
    """法定披露截止日已过但本地仍缺该期财报（防跨月/跨季极端滞后踏空）。"""
    ref_dt = _parse_d10(ref_iso) or _parse_d10(now_str())
    if not ref_dt:
        return False
    y, m = ref_dt.year, ref_dt.month
    settled = f"{y - 1}-09-30" if m <= 4 else f"{y}-03-31" if m <= 8 else f"{y}-06-30" if m <= 10 else f"{y}-09-30"
    rq = fmt_d10(latest_rq)
    return bool(not rq or rq < settled)


@dataclass(frozen=True)
class FinSignal:
    max_rq: str = ""
    max_update: str = ""


@dataclass(frozen=True)
class DivEvent:
    rq: str = ""
    notice_date: str = ""
    plan_notice_date: str = ""
    ex_date: str = ""
    has_cash: bool = False
    canceled: bool = False


@dataclass
class FinProbeResult:
    ok: bool
    signals: Dict[str, FinSignal] = field(default_factory=dict)
    pages: int = 0
    rows: int = 0
    elapsed_ms: float = 0.0
    cached: bool = False
    error: Optional[str] = None


@dataclass
class DivProbeResult:
    ok: bool
    events: Dict[str, List[DivEvent]] = field(default_factory=dict)
    corp_ex_dates: Dict[str, List[str]] = field(default_factory=dict)
    pages: int = 0
    rows: int = 0
    elapsed_ms: float = 0.0
    cached: bool = False
    error: Optional[str] = None


def _em_fetch_page(params: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
    url = f"{EM_DATACENTER_URL}?{urllib.parse.urlencode(params)}"
    last: Optional[Exception] = None
    for attempt in range(2):
        op = _DIRECT_OP if attempt == 0 else _SYS_OP
        try:
            with op.open(urllib.request.Request(url, headers=_UA_HEADERS), timeout=timeout) as resp:
                raw = resp.read()
            obj = json.loads((gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8"))
            if isinstance(obj, dict):
                return obj
            raise RuntimeError("non-dict JSON")
        except Exception as exc:  # noqa: BLE001
            last = exc
    raise RuntimeError(f"{type(last).__name__}: {last}")


def _fetch_em_rows(
    report_name: str, columns: str, base_filter: str, sort_cols: str, sort_types: str, *,
    scope_codes: Optional[Sequence[str]] = None, timeout: float = 5.0,
    fetch_page_fn: Callable[[Dict[str, Any], float], Dict[str, Any]] = _em_fetch_page,
) -> Tuple[List[Dict[str, Any]], int, bool]:
    """返回 (rows, pages_fetched, complete_market)；同时核对 pages 与 count 绝不静默截断分页。"""
    def _pull_page(flt: str, page_no: int) -> Tuple[List[Dict[str, Any]], int]:
        obj = fetch_page_fn(
            {"reportName": report_name, "columns": columns, "filter": flt, "pageNumber": page_no,
             "pageSize": PAGE_SIZE, "sortColumns": sort_cols, "sortTypes": sort_types},
            timeout,
        )
        code = obj.get("code")
        if code == 9201:  # 东财标准空集码："返回数据为空"
            return [], 0
        res = obj.get("result")
        if code != 0 or not isinstance(res, dict) or not isinstance(res.get("data"), list):
            raise RuntimeError(f"EM {report_name} code={code} msg={obj.get('message')}")
        cnt_pages = math.ceil(max(0, int(res.get("count") or 0)) / PAGE_SIZE)
        return res["data"], max(1, int(res.get("pages") or 1), cnt_pages)

    rows, total_pages = _pull_page(base_filter, 1)
    if total_pages <= 1:
        return rows, 1, True
    if total_pages <= MAX_MARKET_PAGES:
        for p in range(2, total_pages + 1):
            more, _ = _pull_page(base_filter, p)
            rows.extend(more)
        return rows, total_pages, True
    clean_scope = sorted({str(c).split(".")[0].strip() for c in (scope_codes or ()) if str(c).strip()})
    if not clean_scope:
        raise RuntimeError(f"EM {report_name} pages={total_pages}>{MAX_MARKET_PAGES} without scope_codes")
    scoped_rows, pages_used = [], 1
    for idx in range(0, len(clean_scope), SCOPE_CHUNK_SIZE):
        chunk = clean_scope[idx:idx + SCOPE_CHUNK_SIZE]
        flt = f"{base_filter}(SECURITY_CODE in ({','.join(f'\"{c}\"' for c in chunk)}))"
        c_rows, c_pages = _pull_page(flt, 1)
        pages_used += 1
        if c_pages > MAX_SCOPE_PAGES:
            raise RuntimeError(f"EM {report_name} scoped pages={c_pages}>{MAX_SCOPE_PAGES}")
        scoped_rows.extend(c_rows)
        for p in range(2, c_pages + 1):
            more, _ = _pull_page(flt, p)
            pages_used += 1
            scoped_rows.extend(more)
    return scoped_rows, pages_used, False


def _read_probe_cache(path: Optional[Path], req_scope: Sequence[str], cutoff: str, force: bool) -> Optional[Dict[str, Any]]:
    if force or not path or not path.is_file() or (time.time() - path.stat().st_mtime) >= PROBE_CACHE_TTL_S:
        return None
    doc = read_json(path)
    if not isinstance(doc, dict) or not doc.get("ok") or not (c_cut := str(doc.get("cutoff") or "")) or c_cut > cutoff:
        return None
    if doc.get("complete_market"):
        return doc
    cached_scope = set(doc.get("scope_codes") or ())
    return doc if (req_scope and set(req_scope).issubset(cached_scope)) else None


def probe_finance(
    quote_iso: str, *, cache_dir: Optional[Path] = None, scope_codes: Optional[Sequence[str]] = None,
    force: bool = False, lookback_days: int = PROBE_LOOKBACK_DAYS, timeout: float = 5.0,
    fetch_page_fn: Callable[[Dict[str, Any], float], Dict[str, Any]] = _em_fetch_page,
) -> FinProbeResult:
    """1 次请求探测近 35 天全市场财报首次披露与会计差错更正（RPT_LICO_FN_CPD）。"""
    t0 = time.perf_counter()
    ref_dt = _parse_d10(quote_iso) or _parse_d10(now_str())
    if not ref_dt:
        return FinProbeResult(ok=False, error="invalid quote_iso")
    ref_d10 = ref_dt.strftime("%Y-%m-%d")
    cutoff = (ref_dt - timedelta(days=max(7, int(lookback_days)))).strftime("%Y-%m-%d")
    max_notice = (ref_dt + timedelta(days=7)).strftime("%Y-%m-%d")
    clean_scope = sorted({str(c).split(".")[0].strip() for c in (scope_codes or ()) if str(c).strip()})
    c_path = (cache_dir / f"probe_fin_{ref_d10.replace('-', '')}.json") if cache_dir else None
    if cached := _read_probe_cache(c_path, clean_scope, cutoff, force):
        rows, pages, is_cached = (cached.get("rows_data") or []), int(cached.get("pages") or 1), True
    else:
        try:
            rows, pages, complete = _fetch_em_rows(
                "RPT_LICO_FN_CPD", "SECURITY_CODE,REPORTDATE,UPDATE_DATE,NOTICE_DATE",
                f"(UPDATE_DATE>='{cutoff}')", "UPDATE_DATE,SECURITY_CODE", "-1,-1",
                scope_codes=clean_scope, timeout=timeout, fetch_page_fn=fetch_page_fn,
            )
            is_cached = False
            if c_path:
                write_json_atomic(c_path, {"ok": True, "cutoff": cutoff, "complete_market": complete,
                                           "scope_codes": clean_scope, "pages": pages, "rows_data": rows}, compact=True)
        except Exception as exc:  # noqa: BLE001
            return FinProbeResult(ok=False, elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1), error=str(exc))

    agg: Dict[str, Tuple[str, str]] = {}
    for r in rows:
        c6 = str(r.get("SECURITY_CODE") or "").strip()
        rq = fmt_d10(r.get("REPORTDATE")) or ""
        valid_rq = rq if (c6 and len(rq) == 10 and rq.endswith(_QUARTER_ENDS) and rq <= ref_d10) else ""
        if not valid_rq:
            continue
        raw_upd = max(fmt_d10(r.get("UPDATE_DATE")) or "", fmt_d10(r.get("NOTICE_DATE")) or "")
        valid_upd = _clamp_notice_d10(raw_upd, ref_d10, max_notice)
        prev_rq, prev_upd = agg.get(c6, ("", ""))
        agg[c6] = (max(prev_rq, valid_rq), max(prev_upd, valid_upd))
    signals = {c6: FinSignal(max_rq=mrq, max_update=mupd) for c6, (mrq, mupd) in agg.items() if (mrq or mupd)}
    return FinProbeResult(ok=True, signals=signals, pages=pages, rows=len(rows),
                          elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1), cached=is_cached)


def _load_local_corp_ex_dates(db_path: Optional[Path], cutoff_iso: str, upper_iso: str) -> Dict[str, List[str]]:
    if not db_path or not db_path.is_file():
        return {}
    lo_i, hi_i = int(cutoff_iso.replace("-", "")), int(upper_iso.replace("-", ""))
    out: Dict[str, List[str]] = {}
    try:
        with ro_connect(db_path) as conn:
            if not conn.execute("select 1 from sqlite_master where type='table' and name='corp_action'").fetchone():
                return {}
            for ts_code, ev_d in conn.execute("select ts_code, event_date from corp_action where event_date between ? and ? and c > 0", (lo_i, hi_i)):
                c6, d10 = str(ts_code or "").split(".")[0].strip(), fmt_d10(str(ev_d))
                if c6 and d10:
                    out.setdefault(c6, []).append(d10)
    except Exception:  # noqa: BLE001
        return {}
    return out


def probe_dividends(
    quote_iso: str, *, cache_dir: Optional[Path] = None, db_path: Optional[Path] = None,
    scope_codes: Optional[Sequence[str]] = None, force: bool = False,
    lookback_days: int = PROBE_LOOKBACK_DAYS, timeout: float = 5.0,
    fetch_page_fn: Callable[[Dict[str, Any], float], Dict[str, Any]] = _em_fetch_page,
) -> DivProbeResult:
    """1 次请求探测近 35 天全市场分红预案/实施除息更新（RPT_SHAREBONUS_DET + 本地 corp_action 特别分红互补）。"""
    t0 = time.perf_counter()
    ref_dt = _parse_d10(quote_iso) or _parse_d10(now_str())
    if not ref_dt:
        return DivProbeResult(ok=False, error="invalid quote_iso")
    ref_d10 = ref_dt.strftime("%Y-%m-%d")
    cutoff = (ref_dt - timedelta(days=max(7, int(lookback_days)))).strftime("%Y-%m-%d")
    max_notice = (ref_dt + timedelta(days=7)).strftime("%Y-%m-%d")
    corp_map = _load_local_corp_ex_dates(db_path, cutoff, (ref_dt + timedelta(days=15)).strftime("%Y-%m-%d"))
    clean_scope = sorted({str(c).split(".")[0].strip() for c in (scope_codes or ()) if str(c).strip()})
    c_path = (cache_dir / f"probe_div_{ref_d10.replace('-', '')}.json") if cache_dir else None
    if cached := _read_probe_cache(c_path, clean_scope, cutoff, force):
        rows, pages, is_cached = (cached.get("rows_data") or []), int(cached.get("pages") or 1), True
    else:
        try:
            rows, pages, complete = _fetch_em_rows(
                "RPT_SHAREBONUS_DET",
                "SECURITY_CODE,REPORT_DATE,PLAN_NOTICE_DATE,NOTICE_DATE,EQUITY_RECORD_DATE,EX_DIVIDEND_DATE,ASSIGN_PROGRESS,IMPL_PLAN_PROFILE,PRETAX_BONUS_RMB",
                f"(NOTICE_DATE>='{cutoff}')", "NOTICE_DATE,SECURITY_CODE", "-1,-1",
                scope_codes=clean_scope, timeout=timeout, fetch_page_fn=fetch_page_fn,
            )
            is_cached = False
            if c_path:
                write_json_atomic(c_path, {"ok": True, "cutoff": cutoff, "complete_market": complete,
                                           "scope_codes": clean_scope, "pages": pages, "rows_data": rows}, compact=True)
        except Exception as exc:  # noqa: BLE001
            return DivProbeResult(ok=False, corp_ex_dates=corp_map, elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1), error=str(exc))

    events: Dict[str, List[DivEvent]] = {}
    for r in rows:
        c6 = str(r.get("SECURITY_CODE") or "").strip()
        if not c6:
            continue
        rq = fmt_d10(r.get("REPORT_DATE")) or ""
        p_dt = _clamp_notice_d10(fmt_d10(r.get("PLAN_NOTICE_DATE")) or "", ref_d10, max_notice)
        n_dt = _clamp_notice_d10(max(fmt_d10(r.get("NOTICE_DATE")) or "", p_dt), ref_d10, max_notice)
        ex_dt = fmt_d10(r.get("EX_DIVIDEND_DATE")) or fmt_d10(r.get("EQUITY_RECORD_DATE")) or ""
        prog, plan = str(r.get("ASSIGN_PROGRESS") or ""), str(r.get("IMPL_PLAN_PROFILE") or "")
        canceled = any(k in prog for k in _SKIP_PROGRESS)
        has_cash = (not canceled) and _parse_cash_plan(plan, r.get("PRETAX_BONUS_RMB"))
        events.setdefault(c6, []).append(DivEvent(rq=rq, notice_date=n_dt, plan_notice_date=p_dt, ex_date=ex_dt, has_cash=has_cash, canceled=canceled))
    return DivProbeResult(ok=True, events=events, corp_ex_dates=corp_map, pages=pages, rows=len(rows),
                          elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1), cached=is_cached)


def _notice_newer_than_sync(last_ok_raw: Optional[str], event_d10: str, ref_iso: str) -> bool:
    """支持盘后同日修订（16:30 跑完链后当晚 20:00 发更正公告）：次日自动补刷 1 次后即封口，绝不连日死循环。"""
    if not event_d10:
        return False
    raw = str(last_ok_raw or "").strip()
    last_d10, ref_d10 = (fmt_d10(raw) or ""), (fmt_d10(ref_iso) or "")
    if not last_d10:
        return True
    if event_d10 > last_d10:
        return True
    if event_d10 == last_d10 and ref_d10 > last_d10:
        hhmmss = raw[11:19] if len(raw) >= 19 else ""
        return (not hhmmss) or (hhmmss < "22:00:00")
    return False


def _retry_due_for_lag(last_ok_d10: str, event_d10: str, ref_iso: str) -> bool:
    """探针见新事件而 TDX 未入库时：首周每日追赶，8~21 天每 5 天追赶，超 21 天且已在事件+3d 后拉取过则封顶。"""
    ref_dt, last_dt = _parse_d10(ref_iso), _parse_d10(last_ok_d10)
    if not ref_dt or not last_dt:
        return True
    gap = (ref_dt - last_dt).days
    if gap <= 0:
        return False
    if ev_dt := _parse_d10(event_d10):
        age = (ref_dt - ev_dt).days
        if age > 21 and (last_dt - ev_dt).days >= 3:
            return False
        return gap >= (1 if age <= 7 else 5)
    return gap >= 5


def _match_local_div_rows(ev: DivEvent, by_rq: Dict[str, List[Dict[str, Any]]], non_q_rows: Sequence[Dict[str, Any]], all_rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if ev.rq and (exact := by_rq.get(ev.rq)):
        return exact
    ann_keys = {d for d in (ev.plan_notice_date, ev.notice_date) if d}
    if ann_keys and (nq := [r for r in non_q_rows if (fmt_d10(r.get("rq")) in ann_keys or fmt_d10(r.get("announce")) in ann_keys)]):
        return nq
    if ev_ex := _parse_d10(ev.ex_date):
        if ex_m := [r for r in all_rows if _parse_cash_plan(str(r.get("plan") or "")) and (ld := _parse_d10(r.get("ex_date"))) and -7 <= (ld - ev_ex).days <= 2]:
            return ex_m
    return []


def dividend_needs_sync(
    cache: Any, code6: str, quote_iso: str, div_rows: Sequence[Dict[str, Any]], *,
    full: bool = False, run_date: str = "", probe: Optional[DivProbeResult] = None,
    fallback_ttl_fn: Optional[Callable[[str, Optional[str], Sequence[Dict[str, Any]]], int]] = None,
    cache_fresh_fn: Optional[Callable[..., bool]] = None,
) -> Tuple[bool, str]:
    """判定分红表是否需要重拉；返回 (need_sync, reason)。"""
    if full:
        return True, "full"
    eff_rd = run_date or (fmt_d10(quote_iso) or "").replace("-", "")
    if eff_rd and cache.fetched_today(code6, "dividend", eff_rd):
        return False, ""
    last_ok_raw = cache.last_ok(code6, "dividend")
    last_ok_d10 = fmt_d10(last_ok_raw)
    if not last_ok_d10:
        return True, "init"
    is_fresh = cache_fresh_fn or (lambda c, k, i, d, r: False)
    if probe is None or not probe.ok:
        ttl = fallback_ttl_fn(code6, quote_iso, div_rows) if fallback_ttl_fn else 14
        return (True, "fallback_ttl") if not is_fresh(cache, code6, "dividend", ttl, quote_iso) else (False, "")

    by_rq: Dict[str, List[Dict[str, Any]]] = {}
    non_q_rows: List[Dict[str, Any]] = []
    for r in div_rows:
        if rq := fmt_d10(r.get("rq")):
            by_rq.setdefault(rq, []).append(r)
            if not rq.endswith(_QUARTER_ENDS):
                non_q_rows.append(r)

    for ev in probe.events.get(code6, ()):
        matched = _match_local_div_rows(ev, by_rq, non_q_rows, div_rows)
        if _notice_newer_than_sync(last_ok_raw, ev.notice_date, quote_iso) and (ev.has_cash or bool(matched)):
            return True, "probe_hit"
        if not ev.has_cash:
            continue
        if not matched:
            if _retry_due_for_lag(last_ok_d10, ev.notice_date or ev.plan_notice_date, quote_iso):
                return True, "probe_hit"
        elif ev.ex_date and not any(fmt_d10(m.get("ex_date")) for m in matched):
            if _retry_due_for_lag(last_ok_d10, ev.notice_date or ev.ex_date, quote_iso):
                return True, "probe_hit"

    if corp_dates := probe.corp_ex_dates.get(code6):
        unused_local = sorted({
            dt for r in div_rows
            if _parse_cash_plan(str(r.get("plan") or "")) and (dt := _parse_d10(r.get("ex_date"))) is not None
        })
        for c_iso in sorted(set(corp_dates)):
            c_dt = _parse_d10(c_iso)
            if not c_dt:
                continue
            hit_ld = next((ld for ld in unused_local if -7 <= (ld - c_dt).days <= 2), None)
            if hit_ld is not None:
                unused_local.remove(hit_ld)
            elif _retry_due_for_lag(last_ok_d10, c_iso, quote_iso):
                return True, "probe_hit"

    if not is_fresh(cache, code6, "dividend", baseline_ttl_days(code6), quote_iso):
        return True, "baseline_30d"
    return False, ""


def finance_needs_sync(
    cache: Any, code6: str, iface: str, quote_iso: str, latest_rq: Optional[str], *,
    full: bool = False, run_date: str = "", probe: Optional[FinProbeResult] = None,
    fallback_ttl_fn: Optional[Callable[[str, Optional[str], Optional[str]], int]] = None,
    cache_fresh_fn: Optional[Callable[..., bool]] = None,
) -> Tuple[bool, str]:
    """判定三大财报或银行专项指标是否需要重拉；返回 (need_sync, reason)。"""
    if full:
        return True, "full"
    eff_rd = run_date or (fmt_d10(quote_iso) or "").replace("-", "")
    if eff_rd and cache.fetched_today(code6, iface, eff_rd):
        return False, ""
    rq, last_ok_raw = fmt_d10(latest_rq), cache.last_ok(code6, iface)
    last_ok_d10 = fmt_d10(last_ok_raw)
    if not rq or not last_ok_d10:
        return True, "init"
    is_fresh = cache_fresh_fn or (lambda c, k, i, d, r: False)
    min_catchup = 3 if iface == "bank" else 2
    if is_lagging_settled_rq(quote_iso, rq) and not is_fresh(cache, code6, iface, min_catchup, quote_iso):
        return True, "statutory_catchup"
    if probe is None or not probe.ok:
        base_ttl = fallback_ttl_fn(code6, quote_iso, rq) if fallback_ttl_fn else 7
        ttl = max(3, base_ttl) if iface == "bank" else base_ttl
        return (True, "fallback_ttl") if not is_fresh(cache, code6, iface, ttl, quote_iso) else (False, "")

    if sig := probe.signals.get(code6):
        if _notice_newer_than_sync(last_ok_raw, sig.max_update, quote_iso):
            return True, "probe_hit"
        if sig.max_rq and sig.max_rq > rq:
            if iface == "bank" and is_fresh(cache, code6, iface, 2, quote_iso):
                return False, ""
            if _retry_due_for_lag(last_ok_d10, sig.max_update, quote_iso):
                return True, "probe_hit"

    if not is_fresh(cache, code6, iface, baseline_ttl_days(code6), quote_iso):
        return True, "baseline_30d"
    return False, ""


def probe_and_log_div(
    quote_iso: str, cache_dir: Optional[Path], db_path: Optional[Path],
    scope_codes: Iterable[str], force: bool, log_fn: Optional[Callable[[str], None]] = None,
) -> DivProbeResult:
    res = probe_dividends(quote_iso, cache_dir=cache_dir, db_path=db_path, scope_codes=list(scope_codes), force=force)
    if log_fn:
        if res.ok:
            tag = " [缓存]" if res.cached else ""
            log_fn(f"     探针[分红]: ok（{res.pages}页/{res.rows}条/{res.elapsed_ms:.0f}ms{tag}，东财 {len(res.events)} 只 + 本地权息 {len(res.corp_ex_dates)} 只）")
        else:
            log_fn(f"     探针[分红]: 异常自动降级分档TTL（{res.error}）")
    return res


def probe_and_log_fin(
    quote_iso: str, cache_dir: Optional[Path], scope_codes: Iterable[str],
    force: bool, log_fn: Optional[Callable[[str], None]] = None,
) -> FinProbeResult:
    res = probe_finance(quote_iso, cache_dir=cache_dir, scope_codes=list(scope_codes), force=force)
    if log_fn:
        if res.ok:
            tag = " [缓存]" if res.cached else ""
            log_fn(f"     探针[财报]: ok（{res.pages}页/{res.rows}条/{res.elapsed_ms:.0f}ms{tag}，覆盖 {len(res.signals)} 只）")
        else:
            log_fn(f"     探针[财报]: 异常自动降级分档TTL（{res.error}）")
    return res
