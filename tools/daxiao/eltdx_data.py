# -*- coding: utf-8 -*-
"""eltdx 取数与本地库（收盘链专用）：F10Client(7615) + TdxClient(7709 银行专项) + 分档缓存/增量/低并发熔断。"""
from __future__ import annotations

import concurrent.futures, http.client, json, re, threading, time, urllib.parse, zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from eltdx import F10Client, TdxClient
import eltdx.f10._http as _elt_http
import eltdx.f10.client as _elt_fc
from tools._common import fmt_d10, now_str, open_db, safe_float
from tools.daxiao import event_probe as ep

DEFAULT_WORKERS = 2
MAX_WORKERS = 3
STOCK_BREAKER_FAILS = 2
GLOBAL_BREAKER_NET_FAILS = 10

_DDL = (
    "CREATE TABLE IF NOT EXISTS pepb(code TEXT, indicator TEXT, trade_date TEXT, value REAL, close REAL, fetched_at TEXT, PRIMARY KEY(code, indicator, trade_date))",
    "CREATE TABLE IF NOT EXISTS dividend(code TEXT, rq TEXT, announce TEXT, plan TEXT, eps REAL, roe REAL, payout REAL, ex_date TEXT, pay_date TEXT, status TEXT, raw TEXT, fetched_at TEXT, PRIMARY KEY(code, rq, plan))",
    "CREATE TABLE IF NOT EXISTS finance(code TEXT, report_type TEXT, rq TEXT, fields TEXT, nhytype INTEGER, fetched_at TEXT, PRIMARY KEY(code, report_type, rq))",
    "CREATE TABLE IF NOT EXISTS bank_metrics(code TEXT, rq TEXT, core_tier1 REAL, capital REAL, npl REAL, coverage REAL, raw TEXT, fetched_at TEXT, PRIMARY KEY(code, rq))",
    "CREATE TABLE IF NOT EXISTS fetch_log(code TEXT, interface TEXT, run_date TEXT, fetched_at TEXT, ok INTEGER, error TEXT, PRIMARY KEY(code, interface, run_date))",
)
_BANK_LABELS = {"核心一级资本充足率%": "core_tier1", "资本充足率%": "capital", "不良贷款率%": "npl", "不良贷款拨备覆盖率%": "coverage"}
_BANK_COLS = tuple(_BANK_LABELS.values())
_DIV_COLS = ("rq", "announce", "plan", "eps", "roe", "payout", "ex_date", "pay_date", "status", "raw")


def to_tdx(ts_code: str) -> Tuple[str, str]:
    code, _, exch = ts_code.partition(".")
    return code, {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exch.upper(), "sh")

def _f(v: Any) -> Optional[float]:
    return None if v in (None, "", "---") else safe_float(str(v).replace(",", ""))

def _date(s: Any) -> Optional[str]:
    return fmt_d10(s) or (str(s or "").strip()[:10] or None)

def _rs_rows(tables: List[Any], idx: int = 0) -> List[Any]:
    return (getattr(tables[idx], "rows", None) or []) if len(tables) > idx else []

def _parse_d10(s: Optional[str]) -> Optional[datetime]:
    d10 = fmt_d10(s) or str(s or "").strip()[:10]
    try:
        return datetime.strptime(d10, "%Y-%m-%d") if len(d10) == 10 else None
    except ValueError:
        return None

def _stagger(key: str, span: int) -> int:
    return (zlib.crc32(key.encode("utf-8")) % span) if span > 1 else 0


class EltCache:
    """data/panel_v2/daxiao/cache/eltdx.sqlite：主线程独占读写，历史存一份 + 分档增量去重。"""
    def __init__(self, path: Path):
        self.path, self.conn = path, open_db(path, wal=False, ddl=_DDL)
    def close(self) -> None:
        self.conn.close()
    def _one(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None
    def _replace(self, table: str, cols: str, rows: List[Tuple[Any, ...]], del_where: str = "", del_p: Tuple[Any, ...] = (), *, commit: bool = True) -> int:
        if del_where:
            self.conn.execute(f"delete from {table} where {del_where}", del_p)
        if rows:
            ph = ",".join("?" * (cols.count(",") + 1))
            self.conn.executemany(f"insert or replace into {table}({cols}) values({ph})", rows)
        if commit:
            self.conn.commit()
        return len(rows)
    def fetched_today(self, code: str, interface: str, run_date: str) -> bool:
        return bool(self._one("select ok from fetch_log where code=? and interface=? and run_date=?", (code, interface, run_date)))
    def last_ok(self, code: str, interface: str) -> Optional[str]:
        return self._one("select max(fetched_at) from fetch_log where code=? and interface=? and ok=1", (code, interface)) or None
    def count_pepb_codes(self) -> int:
        return int(self._one("select count(distinct code) from pepb") or 0)
    def pepb_meta(self, code: str, indicator: str) -> Tuple[int, Optional[str], Optional[float]]:
        row = self.conn.execute("select count(*), max(trade_date), min(value) from pepb where code=? and indicator=? and value is not null", (code, indicator)).fetchone()
        return (int(row[0] or 0), row[1], safe_float(row[2])) if row else (0, None, None)
    def latest_finance_rq(self, code: str, report_type: str) -> Tuple[Optional[str], int]:
        row = self.conn.execute("select rq, nhytype from finance where code=? and report_type=? order by rq desc limit 1", (code, report_type)).fetchone()
        return (row[0], int(row[1] or 0)) if row else (None, 0)
    def failed_today(self, run_date: str) -> List[Tuple[str, str]]:
        return [(r[0], r[1]) for r in self.conn.execute("select code, interface from fetch_log where run_date=? and ok=0", (run_date,))]
    def log(self, code: str, interface: str, run_date: str, ok: bool, error: Optional[str] = None, *, commit: bool = True, fetched_at: Optional[str] = None) -> None:
        self._replace("fetch_log", "code,interface,run_date,fetched_at,ok,error", [(code, interface, run_date, fetched_at or now_str(), int(bool(ok)), error)], commit=commit)
    def put_pepb(self, code: str, indicator: str, rows: Iterable[Sequence[Any]], fetched_at: str, replace: bool = True, *, commit: bool = True) -> int:
        return self._replace("pepb", "code,indicator,trade_date,value,close,fetched_at",
                             [(code, indicator, r[0], r[1], r[2], fetched_at) for r in rows], "code=? and indicator=?" if replace else "", (code, indicator), commit=commit)
    def get_pepb(self, code: str, indicator: str) -> List[Tuple[str, float, Optional[float]]]:
        return [(r[0], r[1], r[2]) for r in self.conn.execute("select trade_date,value,close from pepb where code=? and indicator=? order by trade_date", (code, indicator)) if r[1] is not None]
    def put_dividend(self, code: str, rows: Iterable[Dict[str, Any]], fetched_at: str, *, commit: bool = True) -> int:
        return self._replace("dividend", f"code,{','.join(_DIV_COLS)},fetched_at", [(code, *(r[c] for c in _DIV_COLS), fetched_at) for r in rows], "code=?", (code,), commit=commit)
    def get_dividend(self, code: str) -> List[Dict[str, Any]]:
        return [dict(zip(_DIV_COLS, r)) for r in self.conn.execute(f"select {','.join(_DIV_COLS)} from dividend where code=? order by rq", (code,))]
    def put_finance(self, code: str, report_type: str, rows: Iterable[Tuple[str, Dict[str, Any]]], nhytype: int, fetched_at: str, *, commit: bool = True) -> int:
        return self._replace("finance", "code,report_type,rq,fields,nhytype,fetched_at",
                             [(code, report_type, rq, json.dumps(vals, ensure_ascii=False), nhytype, fetched_at) for rq, vals in rows], "code=? and report_type=?", (code, report_type), commit=commit)
    def get_finance(self, code: str, report_type: str) -> List[Tuple[str, Dict[str, Any], int]]:
        return [(rq, json.loads(vals), int(nh or 0)) for rq, vals, nh in self.conn.execute("select rq,fields,nhytype from finance where code=? and report_type=? order by rq", (code, report_type))]
    def put_bank(self, code: str, rq: str, metrics: Dict[str, Any], fetched_at: str, *, commit: bool = True) -> None:
        self._replace("bank_metrics", f"code,rq,{','.join(_BANK_COLS)},raw,fetched_at",
                      [(code, rq, *(metrics.get(c) for c in _BANK_COLS), json.dumps(metrics, ensure_ascii=False), fetched_at)], commit=commit)
    def get_bank(self, code: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(f"select rq,{','.join(_BANK_COLS)},raw from bank_metrics where code=? order by rq desc limit 1", (code,)).fetchone()
        return None if not row else {"rq": row[0], **dict(zip(_BANK_COLS, row[1:5])), "raw": json.loads(row[5] or "{}")}


def cache_fresh(cache: EltCache, code6: str, interface: str, days: int = 7, ref_iso: Optional[str] = None) -> bool:
    last_dt = _parse_d10(cache.last_ok(code6, interface))
    ref_dt = _parse_d10(ref_iso) or _parse_d10(now_str())
    return bool(last_dt and ref_dt and (ref_dt - last_dt).days < max(1, int(days)))


def finance_ttl_days(code6: str, ref_iso: Optional[str], latest_rq: Optional[str]) -> int:
    """按 A 股法定财报披露期 + 已入库报告期双因子分档 TTL（探针异常时的安全降级兜底）。"""
    ref_dt = _parse_d10(ref_iso) or _parse_d10(now_str())
    if not ref_dt:
        return 7
    y, m, d, rq = ref_dt.year, ref_dt.month, ref_dt.day, fmt_d10(latest_rq)
    if ep.is_lagging_settled_rq(ref_iso, rq):
        return 2
    active_rq = (f"{y}-03-31" if m == 4 else f"{y - 1}-12-31" if ((m == 1 and d >= 15) or m in (2, 3))
                 else f"{y}-06-30" if m in (7, 8) else f"{y}-09-30" if m == 10 else None)
    return (3 + _stagger(code6, 3)) if (active_rq and rq < active_rq) else (24 + _stagger(code6, 7))


def dividend_ttl_days(code6: str, ref_iso: Optional[str], div_rows: Sequence[Dict[str, Any]]) -> int:
    """分红 TTL：已披露预案尚未定除息日 5-7d；派息高峰月 10-14d；平季 18-24d（确定性哈希错峰）。"""
    ref_dt = _parse_d10(ref_iso) or _parse_d10(now_str())
    y, m = (ref_dt.year, ref_dt.month) if ref_dt else (2026, 6)
    min_yr = str(y - 1)
    if any(parse_dps(r.get("plan") or "") and not r.get("ex_date") and str(r.get("rq") or "")[:4] >= min_yr for r in div_rows):
        return 5 + _stagger(code6, 3)
    return (10 + _stagger(code6, 5)) if m in (1, 4, 5, 6, 7, 8, 12) else (18 + _stagger(code6, 7))


def pepb_sync_plan(
    cache: EltCache, code6: str, indicator: str, ref_iso: str, *,
    live_pb: Optional[float] = None, full: bool = False, force_due: bool = False,
) -> Optional[str]:
    """返回 None（命中缓存跳过）或 'inc_1y[:min_td]' / 'full_10y[:min_td]'（统一使用官方文档窗口）。"""
    cnt, last_td, min_v = cache.pepb_meta(code6, indicator)
    last_d10 = fmt_d10(last_td)
    suf = f":{last_d10}" if last_d10 else ""
    if full:
        return "full_10y" + suf
    last_dt, ref_dt = _parse_d10(last_d10), (_parse_d10(ref_iso) or _parse_d10(now_str()))
    if not ref_dt:
        return "full_10y" + suf
    if not force_due and cnt > 0 and last_dt and cache.fetched_today(code6, f"pepb_{indicator}", ref_dt.strftime("%Y%m%d")):
        return None
    if cnt < 180 or not last_dt:
        return "full_10y" + suf
    data_gap = max(0, (ref_dt - last_dt).days)
    ttl = 3 + _stagger(code6, 3)
    broke_min_pb = (
        indicator == "1" and live_pb is not None and live_pb > 0
        and min_v is not None and live_pb <= min_v and (last_d10 < ref_dt.strftime("%Y-%m-%d"))
    )
    if not force_due and not broke_min_pb and cache_fresh(cache, code6, f"pepb_{indicator}", ttl, ref_iso) and data_gap <= ttl + 5:
        return None
    return ("inc_1y" if data_gap <= 340 else "full_10y") + suf


class _KeepAliveF10Client(F10Client):
    """线程本地直连 IPv4 Keep-Alive F10 客户端：绕过系统代理并复用 TCP 连接，消除逐次握手与 SYN 丢包。"""
    def __init__(self, *, timeout: float = 5.0):
        super().__init__(timeout=timeout)
        self.headers["Connection"] = "keep-alive"
        self._tls, self._conns, self._lock = threading.local(), [], threading.Lock()
    def _drop_conn(self) -> None:
        if (c := getattr(self._tls, "conn", None)) is not None:
            self._tls.conn = None
            try: c.close()
            except Exception: pass  # noqa: BLE001
    def close(self) -> None:
        with self._lock:
            conns, self._conns = list(self._conns), []
        for c in conns:
            try: c.close()
            except Exception: pass  # noqa: BLE001
    def _post(self, entry: str, body: Any):
        u = urllib.parse.urlparse(self.base_url)
        if u.scheme != "http" or not u.hostname or entry == getattr(_elt_fc, "LIMIT_BOARD_LADDER_ENTRY", "") or entry.startswith(getattr(_elt_fc, "_MG_HK_ENTRY_PREFIXES", ())) or entry.startswith(getattr(_elt_fc, "_QH_ENTRY_PREFIXES", ())):
            return super()._post(entry, body)
        path = f"{u.path or '/TQLEX'}?{urllib.parse.urlencode({'Entry': entry})}"
        data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        conn_cls = getattr(_elt_http, "_IPv4HTTPConnection", http.client.HTTPConnection)
        for retry in range(2):
            conn = getattr(self._tls, "conn", None)
            if conn is None:
                conn = conn_cls(u.hostname, u.port or 80, timeout=self.timeout)
                self._tls.conn = conn
                with self._lock: self._conns.append(conn)
            try:
                conn.request("POST", path, body=data, headers=self.headers)
                resp = conn.getresponse()
                raw_bytes = resp.read()
                if (resp.getheader("Connection") or "").lower() == "close":
                    self._drop_conn()
                if resp.status != 200:
                    raise RuntimeError(f"TQLEX HTTP {resp.status} for {entry}")
                raw = json.loads(raw_bytes.decode("utf-8-sig"))
                if not isinstance(raw, dict):
                    raise RuntimeError(f"TQLEX non-object JSON for {entry}")
                return _elt_fc.parse_tqlex_response(entry, body, raw)
            except Exception:  # noqa: BLE001
                self._drop_conn()
                if retry == 1:
                    raise


class EltClient:
    """线程安全低并发 eltdx 客户端：仅做网络 I/O，全局令牌限速，不接触 SQLite。"""

    def __init__(self, interval: float = 0.25, timeout: float = 5.0, workers: int = DEFAULT_WORKERS):
        self.interval = max(0.0, float(interval))
        self.timeout = float(timeout)
        self.workers = max(1, min(MAX_WORKERS, int(workers or 1)))
        self.calls = 0
        self.f10: F10Client = _KeepAliveF10Client(timeout=self.timeout)
        self._rate_lock = threading.Lock()
        self._calls_lock = threading.Lock()
        self._next_mono = 0.0

    def close(self) -> None:
        if hasattr(self.f10, "close"):
            self.f10.close()

    def _throttle(self) -> None:
        if self.interval <= 0:
            return
        with self._rate_lock:
            now_m = time.monotonic()
            wait_s = max(0.0, self._next_mono - now_m)
            self._next_mono = max(now_m, self._next_mono) + self.interval
        if wait_s > 0:
            time.sleep(wait_s)

    def _inc_calls(self) -> None:
        with self._calls_lock:
            self.calls += 1

    def _f10_tables(self, fn, ts_code: str, *args, **kwargs) -> List[Any]:
        code, mkt = to_tdx(ts_code)
        fn_name = getattr(fn, "__name__", "")
        last = None
        for attempt in range(2):
            self._throttle()
            try:
                cur_fn = getattr(self.f10, fn_name, fn) if fn_name else fn
                resp = cur_fn(mkt + code, *args, **kwargs)
                self._inc_calls()
                return getattr(resp, "result_sets", None) or []
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt == 0 and self.interval > 0:
                    time.sleep(min(0.6, max(0.15, self.interval)))
        raise RuntimeError(f"{type(last).__name__}: {last}")

    def pepb(self, ts_code: str, indicator: str, page: int = 2, page_size: int = 1300, window: str = "10Y") -> List[Tuple[str, float, Optional[float]]]:
        tables = self._f10_tables(self.f10.stock_pepb_percentile, ts_code, indicator=indicator, window=window, page=page, page_size=page_size)
        return [(d, v, _f(r.get("N003"))) for r in _rs_rows(tables) if (d := _date(r.get("N001"))) and (v := _f(r.get("N002"))) is not None]

    def dividend(self, ts_code: str) -> List[Dict[str, Any]]:
        tables = self._f10_tables(self.f10.dividend_financing, ts_code, section="fh")
        return [
            {
                "rq": _date(r.get("rq")), "announce": _date(r.get("T003")), "plan": str(r.get("T004") or ""),
                "eps": _f(r.get("T006")), "roe": _f(r.get("T026")), "payout": _f(r.get("glzfl")),
                "ex_date": _date(r.get("T021")), "pay_date": _date(r.get("T023")), "status": str(r.get("T036") or ""),
                "raw": json.dumps(dict(r), ensure_ascii=False, default=str),
            }
            for r in _rs_rows(tables)
        ]

    def finance(self, ts_code: str, report_type: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
        tables = self._f10_tables(self.f10.finance_report, ts_code, report_type)
        meta = _rs_rows(tables, 1)
        nh = int(_f(meta[0].get("nhytype")) or 0) if meta else 0
        rows = [(rq, {k: fv for k, v in r.items() if k != "rq" and (fv := _f(v)) is not None}) for r in _rs_rows(tables) if (rq := _date(r.get("rq")))]
        return rows, nh

    def bank_metrics(self, ts_code: str) -> Optional[Dict[str, Any]]:
        code, mkt = to_tdx(ts_code)
        last = None
        for attempt in range(2):
            self._throttle()
            try:
                with TdxClient(timeout=self.timeout) as tdx:
                    sec = next((x for x in tdx.company_info.category(code, mkt) if "财务分析" in (x.name or "")), None)
                    text = tdx.company_info.content(code, mkt, sec.filename, sec.start, sec.length) if sec else None
                self._inc_calls()
                return parse_bank_text(text or "") if sec else None
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt == 0 and self.interval > 0:
                    time.sleep(min(0.6, max(0.15, self.interval)))
        raise RuntimeError(f"{type(last).__name__}: {last}")

    def fetch_interface(self, ts_code: str, iface: str, mode: str = "", had_dividend: bool = False) -> Tuple[Any, Optional[int]]:
        if iface in ("pepb_0", "pepb_1"):
            ind = iface[-1]
            base_mode, _, min_td = (mode or "").partition(":")
            if base_mode == "full_10y":
                p1 = self.pepb(ts_code, ind, page=1, page_size=1300, window="10Y")
                p2 = self.pepb(ts_code, ind, page=2, page_size=1300, window="10Y")
                if len(p1) >= 1250 and not p2:
                    raise RuntimeError("truncated full_10y: empty page2")
                rows = [v for _, v in sorted({r[0]: r for r in (p1 + p2)}.items())]
            elif base_mode == "inc_1y":
                rows = self.pepb(ts_code, ind, page=1, page_size=300, window="1Y")
            else:
                rows = self.pepb(ts_code, ind)
            if not rows:
                raise RuntimeError("empty")
            if min_td and rows[-1][0] < min_td:
                raise RuntimeError(f"stale pepb tail {rows[-1][0]} < {min_td}")
            return rows, None
        if iface == "dividend":
            rows = self.dividend(ts_code)
            if not rows and had_dividend:
                raise RuntimeError("empty dividend on previously dividend-paying stock")
            return rows, None
        if iface.startswith("fin_"):
            rows, nh = self.finance(ts_code, iface[4:])
            if not rows:
                raise RuntimeError("empty")
            return rows, nh
        if iface == "bank":
            if not (m := self.bank_metrics(ts_code)):
                raise RuntimeError("empty")
            return m, None
        raise ValueError(f"unknown interface: {iface}")


@dataclass
class StockJob:
    ts_code: str
    code6: str
    tasks: List[Tuple[str, str]]
    known_nh: int = 0
    had_dividend: bool = False


def _exec_stock_job(
    client: EltClient, job: StockJob, deadline: float, stop_ev: threading.Event, stock_breaker_n: int,
) -> Tuple[StockJob, List[Tuple[str, str, bool, Any, Optional[int], Optional[str]]], bool]:
    results: List[Tuple[str, str, bool, Any, Optional[int], Optional[str]]] = []
    consec_fail, nh, budget_hit = 0, job.known_nh, False
    for raw_iface, mode in job.tasks:
        if raw_iface == "bank_if_nh1":
            if nh != 1:
                continue
            iface = "bank"
        else:
            iface = raw_iface
        if stop_ev.is_set() or time.monotonic() >= deadline:
            budget_hit = True
            break
        if stock_breaker_n > 0 and consec_fail >= stock_breaker_n:
            results.append((iface, mode, False, None, None, f"CircuitBreaker: stock_consec_fail>={stock_breaker_n}"))
            continue
        try:
            payload, nh_out = client.fetch_interface(job.ts_code, iface, mode=mode, had_dividend=job.had_dividend)
            if nh_out is not None:
                nh = nh_out
            consec_fail = 0
            results.append((iface, mode, True, payload, nh_out, None))
        except Exception as exc:  # noqa: BLE001
            consec_fail += 1
            results.append((iface, mode, False, None, None, f"{type(exc).__name__}: {exc}"))
    return job, results, budget_hit


def commit_interface_result(
    cache: EltCache, code6: str, iface: str, mode: str, ok: bool, payload: Any, nh_out: Optional[int],
    err: Optional[str], run_date: str, now: str, *, replace_full: bool = False, commit: bool = True,
) -> None:
    if ok:
        if iface in ("pepb_0", "pepb_1"):
            base_mode = (mode or "").partition(":")[0]
            prev_cnt = cache.pepb_meta(code6, iface[-1])[0] if (replace_full and base_mode == "full_10y") else 0
            do_rep = bool(replace_full and base_mode == "full_10y" and len(payload) >= prev_cnt * 0.8)
            cache.put_pepb(code6, iface[-1], payload, now, replace=do_rep, commit=False)
        elif iface == "dividend":
            cache.put_dividend(code6, payload, now, commit=False)
        elif iface.startswith("fin_"):
            cache.put_finance(code6, iface[4:], payload, int(nh_out or 0), now, commit=False)
        elif iface == "bank":
            cache.put_bank(code6, fmt_d10(payload.get("rq")) or fmt_d10(run_date) or run_date, payload, now, commit=False)
        cache.log(code6, iface, run_date, True, None, commit=commit, fetched_at=now)
    else:
        cache.log(code6, iface, run_date, False, err, commit=commit, fetched_at=now)


def run_stock_jobs(
    cache: EltCache, client: EltClient, jobs: Sequence[StockJob], *,
    run_date: str, now: str, deadline: float, outcomes: Dict[Tuple[str, str], bool],
    replace_full: bool = False, label: str = "", log_step: int = 20,
    log_fn: Optional[Callable[[str], None]] = None,
    stock_breaker_n: int = STOCK_BREAKER_FAILS,
    global_breaker_net_fails: int = GLOBAL_BREAKER_NET_FAILS,
) -> Tuple[bool, bool]:
    """工作线程仅做网络拉取，主线程顺序批量写入 SQLite；返回 (stopped, global_breaker_tripped)。"""
    if not jobs:
        return False, False
    if time.monotonic() >= deadline:
        return True, False
    stop_ev = threading.Event()
    stopped = False
    breaker_tripped = False
    global_net_fails = 0
    total = len(jobs)

    def _consume(done_idx: int, job: StockJob, results: List[Tuple[str, str, bool, Any, Optional[int], Optional[str]]], budget_hit: bool) -> None:
        nonlocal stopped, breaker_tripped, global_net_fails
        if log_fn and (done_idx == 1 or (log_step > 0 and done_idx % log_step == 0)):
            log_fn(f"  {label} {done_idx}/{total} {job.code6}")
        if budget_hit:
            stopped = True
        if results:
            with cache.conn:
                for iface, mode, ok, payload, nh_out, err in results:
                    commit_interface_result(
                        cache, job.code6, iface, mode, ok, payload, nh_out, err,
                        run_date, now, replace_full=replace_full, commit=False,
                    )
                    outcomes[(job.code6, iface)] = ok
                    if ok:
                        global_net_fails = 0
                    elif not (err or "").startswith("CircuitBreaker:"):
                        global_net_fails += 1
        if global_breaker_net_fails > 0 and global_net_fails >= global_breaker_net_fails:
            stopped = True
            breaker_tripped = True
            stop_ev.set()

    workers = max(1, min(MAX_WORKERS, client.workers, total))
    if workers == 1:
        for idx, job in enumerate(jobs, 1):
            if stopped or time.monotonic() >= deadline:
                stopped = True
                break
            _, res, b_hit = _exec_stock_job(client, job, deadline, stop_ev, stock_breaker_n)
            _consume(idx, job, res, b_hit)
        return stopped, breaker_tripped

    max_inflight = workers * 2
    it = iter(jobs)
    inflight: set = set()
    done_cnt = 0

    def _fill_pool(ex: concurrent.futures.ThreadPoolExecutor) -> None:
        nonlocal stopped
        while len(inflight) < max_inflight and not stop_ev.is_set():
            if time.monotonic() >= deadline:
                stopped = True
                stop_ev.set()
                return
            try:
                nxt = next(it)
            except StopIteration:
                return
            inflight.add(ex.submit(_exec_stock_job, client, nxt, deadline, stop_ev, stock_breaker_n))

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        _fill_pool(ex)
        while inflight:
            done, inflight = concurrent.futures.wait(inflight, return_when=concurrent.futures.FIRST_COMPLETED)
            for fut in done:
                done_cnt += 1
                job, res, b_hit = fut.result()
                _consume(done_cnt, job, res, b_hit)
            _fill_pool(ex)
        if not stopped:
            try:
                next(it)
                stopped = True
            except StopIteration:
                pass
    return stopped, breaker_tripped

def build_div_jobs(
    cache: EltCache, codes: Sequence[str], quote_iso: str, full: bool, *,
    run_date: str = "", div_probe: Optional[ep.DivProbeResult] = None,
) -> List[StockJob]:
    return [
        StockJob(ts, c6, [("dividend", "")], had_dividend=bool(dr))
        for ts in codes for c6 in (ts.split(".")[0],) for dr in (cache.get_dividend(c6),)
        if ep.dividend_needs_sync(cache, c6, quote_iso, dr, full=full, run_date=run_date, probe=div_probe,
                                  fallback_ttl_fn=dividend_ttl_days, cache_fresh_fn=cache_fresh)[0]
    ]

def build_retry_jobs(cache: EltCache, pairs: Sequence[Tuple[str, str]], by_c6: Dict[str, str], quote_iso: str, full: bool) -> List[StockJob]:
    grouped: Dict[str, List[Tuple[str, str]]] = {}
    for c6, iface in pairs:
        if by_c6.get(c6) and (iface in ("pepb_0", "pepb_1", "dividend", "bank") or iface.startswith("fin_")):
            mode = (pepb_sync_plan(cache, c6, iface[-1], quote_iso, full=full, force_due=True) or "inc_1y") if iface in ("pepb_0", "pepb_1") else ""
            grouped.setdefault(c6, []).append((iface, mode))
    return [StockJob(by_c6[c6], c6, tasks, had_dividend=bool(cache.get_dividend(c6))) for c6, tasks in grouped.items()]

def sync_pool_and_todo(
    cache: EltCache, client: EltClient, *, pool: Sequence[str], todo: Sequence[str],
    universe: Dict[str, Dict[str, Any]], by_c6: Dict[str, str], run_date: str, quote_iso: str,
    now: str, deadline: float, outcomes: Dict[Tuple[str, str], bool], full: bool = False,
    retry_failed: bool = False, skip_eltdx: bool = False, stopped: bool = False, brk: bool = False,
    log_fn: Optional[Callable[[str], None]] = None,
    fin_probe: Optional[ep.FinProbeResult] = None, div_probe: Optional[ep.DivProbeResult] = None,
) -> Tuple[bool, bool]:
    run_kw = dict(run_date=run_date, now=now, deadline=deadline, outcomes=outcomes, replace_full=full, log_fn=log_fn)
    if retry_failed:
        r_jobs = build_retry_jobs(cache, cache.failed_today(run_date), by_c6, quote_iso, full)
        return run_stock_jobs(cache, client, r_jobs, label="失败重拉", log_step=10, stock_breaker_n=0, global_breaker_net_fails=0, **run_kw)
    if skip_eltdx or stopped:
        return stopped, brk
    pool_jobs: List[StockJob] = []
    for ts in pool:
        c6, live_pb = ts.split(".")[0], (universe.get(ts) or {}).get("pb")
        dr = cache.get_dividend(c6)
        known_nh, fin_due, fin_hit, fin_tasks = 0, False, False, []
        for rt in ("zcfzb", "lyb", "xjllb"):
            rq, nh_c = cache.latest_finance_rq(c6, rt)
            known_nh = nh_c or known_nh
            due, rsn = ep.finance_needs_sync(cache, c6, f"fin_{rt}", quote_iso, rq, full=full, run_date=run_date,
                                             probe=fin_probe, fallback_ttl_fn=finance_ttl_days, cache_fresh_fn=cache_fresh)
            if due:
                fin_tasks.append((f"fin_{rt}", ""))
                fin_due, fin_hit = True, (fin_hit or rsn == "probe_hit")
        tasks = [(f"pepb_{ind}", pl) for ind in ("0", "1")
                 if (pl := pepb_sync_plan(cache, c6, ind, quote_iso, live_pb=live_pb, full=full,
                                          force_due=(fin_hit and not cache.fetched_today(c6, f"pepb_{ind}", run_date))))]
        if (c6, "dividend") not in outcomes and ep.dividend_needs_sync(
            cache, c6, quote_iso, dr, full=full, run_date=run_date, probe=div_probe,
            fallback_ttl_fn=dividend_ttl_days, cache_fresh_fn=cache_fresh,
        )[0]:
            tasks.append(("dividend", ""))
        tasks.extend(fin_tasks)
        bc = cache.get_bank(c6)
        if ep.finance_needs_sync(cache, c6, "bank", quote_iso, (bc or {}).get("rq"), full=full, run_date=run_date,
                                 probe=fin_probe, fallback_ttl_fn=finance_ttl_days, cache_fresh_fn=cache_fresh)[0]:
            if known_nh == 1:
                tasks.append(("bank", ""))
            elif known_nh == 0 and fin_due:
                tasks.append(("bank_if_nh1", ""))
        if tasks:
            pool_jobs.append(StockJob(ts, c6, tasks, known_nh=known_nh, had_dividend=bool(dr)))
    s1, b1 = run_stock_jobs(cache, client, pool_jobs, label="评分池F10", log_step=10, **run_kw)
    stopped, brk = (stopped or s1), (brk or b1)
    if not stopped:
        pool_set = set(pool)
        todo_jobs = [
            StockJob(ts, c6, tasks) for ts in todo if ts not in pool_set for c6 in (ts.split(".")[0],)
            if (tasks := [(f"pepb_{ind}", pl) for ind in ("0", "1") if (pl := pepb_sync_plan(cache, c6, ind, quote_iso, live_pb=(universe.get(ts) or {}).get("pb"), full=full))])
        ]
        s2, b2 = run_stock_jobs(cache, client, todo_jobs, label="候选PE/PB", log_step=20, **run_kw)
        stopped, brk = (stopped or s2), (brk or b2)
    failed_pairs = [k for k, v in outcomes.items() if not v]
    if not stopped and not brk and 0 < len(failed_pairs) <= 20:
        r_jobs = build_retry_jobs(cache, failed_pairs, by_c6, quote_iso, False)
        s3, _ = run_stock_jobs(cache, client, r_jobs, label="失败补捞", log_step=10, stock_breaker_n=0, global_breaker_net_fails=0, **run_kw)
        stopped = stopped or s3
    return stopped, brk

def parse_bank_text(text: str) -> Optional[Dict[str, Any]]:
    if not text or "银行专项指标" not in text: return None
    out: Dict[str, Any] = {}
    for ln in text.splitlines():
        parts = [p.strip() for p in ln.split("│")] if ("┌" not in ln and "┬" not in ln) else []
        if len(parts) >= 3 and parts[1] in _BANK_LABELS and (vals := [p for p in parts[2:] if p]):
            out[_BANK_LABELS[parts[1]]] = _f(vals[0].replace("%", ""))
    if len(out) < 4: return None
    m = re.search(r"【6\.银行专项指标】[\s\S]{0,800}?(20\d{2}-\d{2}-\d{2})", text)
    return {**out, "rq": m.group(1) if m else None}

def _series(rows: List[Tuple[str, Dict[str, Any]]], key: str) -> Dict[str, Optional[float]]:
    return {r[0]: r[1].get(key) for r in rows}

def _ttm(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    cur = series.get(rq)
    if cur is None or rq[5:7] == "12": return cur
    py, md = str(int(rq[:4]) - 1), rq[5:]
    pa, ps = series.get(f"{py}-12-31"), series.get(f"{py}-{md}")
    return None if (pa is None or ps is None) else cur + pa - ps

def parse_dps(plan: str) -> Optional[float]:
    if not plan or "不分配" in plan or "不派" in plan: return None
    m = re.search(r"派\s*([\d.]+)\s*元", plan)
    return (v / 10.0) if (m and (v := safe_float(m.group(1))) is not None) else None
