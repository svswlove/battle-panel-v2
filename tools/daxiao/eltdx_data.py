# -*- coding: utf-8 -*-
"""eltdx 取数与本地库（收盘链专用）：F10Client(7615) + TdxClient(7709 银行专项)。"""
from __future__ import annotations

import json, re, sqlite3, time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from eltdx import F10Client, TdxClient
from eltdx.f10 import fields as _fields

BALANCE_GENERAL, BALANCE_BANK = _fields._BALANCE_SHEET_GENERAL, _fields._BALANCE_SHEET_BANK
INCOME_GENERAL, INCOME_BANK = _fields._INCOME_GENERAL, _fields._INCOME_BANK
CASHFLOW_GENERAL, CASHFLOW_BANK = _fields._CASHFLOW_GENERAL, _fields._CASHFLOW_BANK
_SCHEMA = """
CREATE TABLE IF NOT EXISTS pepb(code TEXT, indicator TEXT, trade_date TEXT, value REAL, close REAL, fetched_at TEXT, PRIMARY KEY(code, indicator, trade_date));
CREATE TABLE IF NOT EXISTS dividend(code TEXT, rq TEXT, announce TEXT, plan TEXT, eps REAL, roe REAL, payout REAL, ex_date TEXT, pay_date TEXT, status TEXT, raw TEXT, fetched_at TEXT, PRIMARY KEY(code, rq, plan));
CREATE TABLE IF NOT EXISTS finance(code TEXT, report_type TEXT, rq TEXT, fields TEXT, nhytype INTEGER, fetched_at TEXT, PRIMARY KEY(code, report_type, rq));
CREATE TABLE IF NOT EXISTS bank_metrics(code TEXT, rq TEXT, core_tier1 REAL, capital REAL, npl REAL, coverage REAL, raw TEXT, fetched_at TEXT, PRIMARY KEY(code, rq));
CREATE TABLE IF NOT EXISTS fetch_log(code TEXT, interface TEXT, run_date TEXT, fetched_at TEXT, ok INTEGER, error TEXT, PRIMARY KEY(code, interface, run_date));
"""
_BANK_LABELS = {"核心一级资本充足率%": "core_tier1", "资本充足率%": "capital", "不良贷款率%": "npl", "不良贷款拨备覆盖率%": "coverage"}
_DIV_COLS = ("rq", "announce", "plan", "eps", "roe", "payout", "ex_date", "pay_date", "status", "raw")

def to_tdx(ts_code: str) -> Tuple[str, str]:
    code, _, exch = ts_code.partition(".")
    return code, {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exch.upper(), "sh")

def _f(v: Any) -> Optional[float]:
    if v in (None, "", "---"):
        return None
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None

def _date(s: Any) -> Optional[str]:
    d = str(s or "").strip()[:10]
    return f"{d[:4]}-{d[4:6]}-{d[6:]}" if len(d) == 8 and d.isdigit() else (d or None)

class EltCache:
    """data/panel_v2/daxiao/cache/eltdx.sqlite：历史只存一份 + 当天已拉去重。"""
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(_SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def _one(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None

    def _replace(self, del_sql: Optional[str], del_p: Tuple[Any, ...], ins_sql: str, rows: List[Tuple[Any, ...]]) -> int:
        if del_sql:
            self.conn.execute(del_sql, del_p)
        self.conn.executemany(ins_sql, rows)
        self.conn.commit()
        return len(rows)

    def fetched_today(self, code: str, interface: str, run_date: str) -> bool:
        return bool(self._one("select ok from fetch_log where code=? and interface=? and run_date=?", (code, interface, run_date)))

    def last_ok(self, code: str, interface: str) -> Optional[str]:
        return self._one("select max(fetched_at) from fetch_log where code=? and interface=? and ok=1", (code, interface)) or None

    def count_pepb_codes(self) -> int:
        return int(self._one("select count(distinct code) from pepb") or 0)

    def failed_today(self, run_date: str) -> List[Tuple[str, str]]:
        return [(r[0], r[1]) for r in self.conn.execute("select code, interface from fetch_log where run_date=? and ok=0", (run_date,))]

    def log(self, code: str, interface: str, run_date: str, ok: bool, error: Optional[str] = None) -> None:
        self.conn.execute("insert or replace into fetch_log(code,interface,run_date,fetched_at,ok,error) values(?,?,?,?,?,?)",
                          (code, interface, run_date, time.strftime("%Y-%m-%d %H:%M:%S"), int(bool(ok)), error))
        self.conn.commit()

    def put_pepb(self, code: str, indicator: str, rows: Iterable[Sequence[Any]], fetched_at: str, replace: bool = True) -> int:
        return self._replace("delete from pepb where code=? and indicator=?" if replace else None, (code, indicator),
                             "insert or replace into pepb(code,indicator,trade_date,value,close,fetched_at) values(?,?,?,?,?,?)",
                             [(code, indicator, r[0], r[1], r[2], fetched_at) for r in rows])

    def get_pepb(self, code: str, indicator: str) -> List[Tuple[str, float, Optional[float]]]:
        return [(r[0], r[1], r[2]) for r in self.conn.execute(
            "select trade_date,value,close from pepb where code=? and indicator=? order by trade_date", (code, indicator)) if r[1] is not None]

    def put_dividend(self, code: str, rows: Iterable[Dict[str, Any]], fetched_at: str) -> int:
        return self._replace("delete from dividend where code=?", (code,),
                             f"insert or replace into dividend(code,{','.join(_DIV_COLS)},fetched_at) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                             [(code, *(r[c] for c in _DIV_COLS), fetched_at) for r in rows])

    def get_dividend(self, code: str) -> List[Dict[str, Any]]:
        cur = self.conn.execute(f"select {','.join(_DIV_COLS)} from dividend where code=? order by rq", (code,))
        return [dict(zip(_DIV_COLS, r)) for r in cur.fetchall()]

    def put_finance(self, code: str, report_type: str, rows: Iterable[Tuple[str, Dict[str, Any]]], nhytype: int, fetched_at: str) -> int:
        return self._replace("delete from finance where code=? and report_type=?", (code, report_type),
                             "insert or replace into finance(code,report_type,rq,fields,nhytype,fetched_at) values(?,?,?,?,?,?)",
                             [(code, report_type, rq, json.dumps(vals, ensure_ascii=False), nhytype, fetched_at) for rq, vals in rows])

    def get_finance(self, code: str, report_type: str) -> List[Tuple[str, Dict[str, Any], int]]:
        return [(rq, json.loads(vals), int(nh or 0)) for rq, vals, nh in self.conn.execute(
            "select rq,fields,nhytype from finance where code=? and report_type=? order by rq", (code, report_type))]

    def put_bank(self, code: str, rq: str, metrics: Dict[str, Any], fetched_at: str) -> None:
        self.conn.execute("insert or replace into bank_metrics(code,rq,core_tier1,capital,npl,coverage,raw,fetched_at) values(?,?,?,?,?,?,?,?)",
                          (code, rq, metrics.get("core_tier1"), metrics.get("capital"), metrics.get("npl"),
                           metrics.get("coverage"), json.dumps(metrics, ensure_ascii=False), fetched_at))
        self.conn.commit()

    def get_bank(self, code: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute("select rq,core_tier1,capital,npl,coverage,raw from bank_metrics where code=? order by rq desc limit 1", (code,)).fetchone()
        return None if not row else {"rq": row[0], "core_tier1": row[1], "capital": row[2], "npl": row[3], "coverage": row[4], "raw": json.loads(row[5] or "{}")}

class EltClient:
    def __init__(self, interval: float = 0.5, timeout: float = 3.0):
        self.interval, self.timeout, self.calls = interval, timeout, 0
        self.f10 = F10Client(timeout=timeout)

    def _sleep(self) -> None:
        self.calls += 1
        time.sleep(self.interval)

    def call(self, fn, *args, **kwargs):
        last = None
        for attempt in range(2):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt == 0:
                    time.sleep(1.0)
        raise RuntimeError(f"{type(last).__name__}: {last}")

    def _f10_tables(self, fn, *args, **kwargs) -> List[Any]:
        resp = self.call(fn, *args, **kwargs)
        self._sleep()
        return getattr(resp, "result_sets", None) or []

    def pepb(self, ts_code: str, indicator: str, page: int = 2, page_size: int = 1300) -> List[Tuple[str, float, Optional[float]]]:
        code, market = to_tdx(ts_code)
        tables = self._f10_tables(self.f10.stock_pepb_percentile, market + code, indicator=indicator, window="10Y", page=page, page_size=page_size)
        return [(d, v, _f(r.get("N003"))) for r in (getattr(tables[0], "rows", None) or [])
                if (d := _date(r.get("N001"))) and (v := _f(r.get("N002"))) is not None] if tables else []

    def dividend(self, ts_code: str) -> List[Dict[str, Any]]:
        code, market = to_tdx(ts_code)
        tables = self._f10_tables(self.f10.dividend_financing, market + code, section="fh")
        rows = (getattr(tables[0], "rows", None) or []) if tables else []
        return [{"rq": _date(r.get("rq")), "announce": _date(r.get("T003")), "plan": str(r.get("T004") or ""),
                 "eps": _f(r.get("T006")), "roe": _f(r.get("T026")), "payout": _f(r.get("glzfl")),
                 "ex_date": _date(r.get("T021")), "pay_date": _date(r.get("T023")), "status": str(r.get("T036") or ""),
                 "raw": json.dumps({k: r.get(k) for k in r.keys()}, ensure_ascii=False, default=str)} for r in rows]

    def finance(self, ts_code: str, report_type: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
        code, market = to_tdx(ts_code)
        tables = self._f10_tables(self.f10.finance_report, market + code, report_type)
        nh = int(_f(tables[1].rows[0].get("nhytype")) or 0) if len(tables) > 1 and getattr(tables[1], "rows", None) else 0
        rows = [(rq, {k: fv for k, v in r.items() if k != "rq" and (fv := _f(v)) is not None})
                for r in ((getattr(tables[0], "rows", None) or []) if tables else []) if (rq := _date(r.get("rq")))]
        return rows, nh

    def bank_metrics(self, ts_code: str) -> Optional[Dict[str, Any]]:
        code, market = to_tdx(ts_code)
        with TdxClient(timeout=self.timeout) as tdx:
            sec = next((x for x in tdx.company_info.category(code, market) if "财务分析" in (x.name or "")), None)
            if not sec:
                return None
            text = tdx.company_info.content(code, market, sec.filename, sec.start, sec.length)
        self._sleep()
        return parse_bank_text(text or "")

def parse_bank_text(text: str) -> Optional[Dict[str, Any]]:
    if not text or "银行专项指标" not in text:
        return None
    out: Dict[str, Any] = {}
    for ln in text.splitlines():
        if "┌" not in ln and "┬" not in ln:
            parts = [p.strip() for p in ln.split("│")]
            if len(parts) >= 3 and parts[1] in _BANK_LABELS:
                vals = [p for p in parts[2:] if p]
                if vals:
                    out[_BANK_LABELS[parts[1]]] = _f(vals[0].replace("%", ""))
    if len(out) < 4:
        return None
    m = re.search(r"【6\.银行专项指标】[\s\S]{0,800}?(20\d{2}-\d{2}-\d{2})", text)
    out["rq"] = m.group(1) if m else None
    return out

def _series(rows: List[Tuple[str, Dict[str, Any]]], key: str) -> Dict[str, Optional[float]]:
    return {r[0]: r[1].get(key) for r in rows}

def _latest(rows: List[Tuple[str, Dict[str, Any]]], key: str, rq: str) -> Optional[float]:
    return next((r[1].get(key) for r in reversed(rows) if r[0] == rq), None)

def _ttm(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    cur = series.get(rq)
    if cur is None:
        return None
    y, m, d = rq.split("-")
    if m == "12":
        return cur
    py = str(int(y) - 1)
    pa, ps = series.get(f"{py}-12-31"), series.get(f"{py}-{m}-{d}")
    return None if (pa is None or ps is None) else cur + pa - ps

def _annual_rows(rows: List[Tuple[str, Dict[str, Any]]], n: int = 6) -> List[Tuple[str, Dict[str, Any]]]:
    return [r for r in rows if r[0].endswith("-12-31")][-n:]

def _yoy(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    cur = series.get(rq)
    if cur is None:
        return None
    y, m, d = rq.split("-")
    prev = series.get(f"{int(y) - 1}-{m}-{d}")
    return None if not prev else (cur / prev - 1.0) * 100.0

def _cv(values: Sequence[Optional[float]]) -> Optional[float]:
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 3:
        return None
    mean = sum(vals) / len(vals)
    return None if abs(mean) < 1e-12 else (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5 / abs(mean)

def parse_dps(plan: str) -> Optional[float]:
    if not plan or "不分配" in plan or "不派" in plan:
        return None
    m = re.search(r"派\s*([\d.]+)\s*元", plan)
    try:
        return float(m.group(1)) / 10.0 if m else None
    except ValueError:
        return None
