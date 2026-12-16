# -*- coding: utf-8 -*-
"""eltdx 取数与本地库（收盘链专用）：F10Client(7615) + TdxClient(7709 银行专项)。"""
from __future__ import annotations

import json, re, time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from eltdx import F10Client, TdxClient
from tools._common import fmt_d10, now_str, open_db, safe_float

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

class EltCache:
    """data/panel_v2/daxiao/cache/eltdx.sqlite：历史只存一份 + 当天已拉去重。"""
    def __init__(self, path: Path):
        self.path, self.conn = path, open_db(path, wal=False, ddl=_DDL)
    def close(self) -> None:
        self.conn.close()
    def _one(self, sql: str, params: Tuple[Any, ...] = ()) -> Any:
        row = self.conn.execute(sql, params).fetchone()
        return row[0] if row else None
    def _replace(self, table: str, cols: str, rows: List[Tuple[Any, ...]], del_where: str = "", del_p: Tuple[Any, ...] = ()) -> int:
        if del_where:
            self.conn.execute(f"delete from {table} where {del_where}", del_p)
        ph = ",".join("?" * (cols.count(",") + 1))
        self.conn.executemany(f"insert or replace into {table}({cols}) values({ph})", rows)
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
        self._replace("fetch_log", "code,interface,run_date,fetched_at,ok,error", [(code, interface, run_date, now_str(), int(bool(ok)), error)])

    def put_pepb(self, code: str, indicator: str, rows: Iterable[Sequence[Any]], fetched_at: str, replace: bool = True) -> int:
        return self._replace("pepb", "code,indicator,trade_date,value,close,fetched_at",
                             [(code, indicator, r[0], r[1], r[2], fetched_at) for r in rows], "code=? and indicator=?" if replace else "", (code, indicator))
    def get_pepb(self, code: str, indicator: str) -> List[Tuple[str, float, Optional[float]]]:
        return [(r[0], r[1], r[2]) for r in self.conn.execute(
            "select trade_date,value,close from pepb where code=? and indicator=? order by trade_date", (code, indicator)) if r[1] is not None]

    def put_dividend(self, code: str, rows: Iterable[Dict[str, Any]], fetched_at: str) -> int:
        return self._replace("dividend", f"code,{','.join(_DIV_COLS)},fetched_at", [(code, *(r[c] for c in _DIV_COLS), fetched_at) for r in rows], "code=?", (code,))
    def get_dividend(self, code: str) -> List[Dict[str, Any]]:
        return [dict(zip(_DIV_COLS, r)) for r in self.conn.execute(f"select {','.join(_DIV_COLS)} from dividend where code=? order by rq", (code,))]

    def put_finance(self, code: str, report_type: str, rows: Iterable[Tuple[str, Dict[str, Any]]], nhytype: int, fetched_at: str) -> int:
        return self._replace("finance", "code,report_type,rq,fields,nhytype,fetched_at",
                             [(code, report_type, rq, json.dumps(vals, ensure_ascii=False), nhytype, fetched_at) for rq, vals in rows], "code=? and report_type=?", (code, report_type))
    def get_finance(self, code: str, report_type: str) -> List[Tuple[str, Dict[str, Any], int]]:
        return [(rq, json.loads(vals), int(nh or 0)) for rq, vals, nh in self.conn.execute(
            "select rq,fields,nhytype from finance where code=? and report_type=? order by rq", (code, report_type))]

    def put_bank(self, code: str, rq: str, metrics: Dict[str, Any], fetched_at: str) -> None:
        self._replace("bank_metrics", f"code,rq,{','.join(_BANK_COLS)},raw,fetched_at",
                      [(code, rq, *(metrics.get(c) for c in _BANK_COLS), json.dumps(metrics, ensure_ascii=False), fetched_at)])
    def get_bank(self, code: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(f"select rq,{','.join(_BANK_COLS)},raw from bank_metrics where code=? order by rq desc limit 1", (code,)).fetchone()
        return None if not row else {"rq": row[0], **dict(zip(_BANK_COLS, row[1:5])), "raw": json.loads(row[5] or "{}")}

class EltClient:
    def __init__(self, interval: float = 0.5, timeout: float = 3.0):
        self.interval, self.timeout, self.calls, self.f10 = interval, timeout, 0, F10Client(timeout=timeout)

    def _f10_tables(self, fn, ts_code: str, *args, **kwargs) -> List[Any]:
        code, mkt = to_tdx(ts_code)
        last = None
        for attempt in range(2):
            try:
                resp = fn(mkt + code, *args, **kwargs)
                self.calls += 1
                time.sleep(self.interval)
                return getattr(resp, "result_sets", None) or []
            except Exception as exc:  # noqa: BLE001
                last = exc
                if attempt == 0:
                    time.sleep(1.0)
        raise RuntimeError(f"{type(last).__name__}: {last}")

    def pepb(self, ts_code: str, indicator: str, page: int = 2, page_size: int = 1300) -> List[Tuple[str, float, Optional[float]]]:
        tables = self._f10_tables(self.f10.stock_pepb_percentile, ts_code, indicator=indicator, window="10Y", page=page, page_size=page_size)
        return [(d, v, _f(r.get("N003"))) for r in _rs_rows(tables) if (d := _date(r.get("N001"))) and (v := _f(r.get("N002"))) is not None]
    def dividend(self, ts_code: str) -> List[Dict[str, Any]]:
        tables = self._f10_tables(self.f10.dividend_financing, ts_code, section="fh")
        return [{"rq": _date(r.get("rq")), "announce": _date(r.get("T003")), "plan": str(r.get("T004") or ""),
                 "eps": _f(r.get("T006")), "roe": _f(r.get("T026")), "payout": _f(r.get("glzfl")),
                 "ex_date": _date(r.get("T021")), "pay_date": _date(r.get("T023")), "status": str(r.get("T036") or ""),
                 "raw": json.dumps(dict(r), ensure_ascii=False, default=str)} for r in _rs_rows(tables)]
    def finance(self, ts_code: str, report_type: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
        tables = self._f10_tables(self.f10.finance_report, ts_code, report_type)
        meta = _rs_rows(tables, 1)
        nh = int(_f(meta[0].get("nhytype")) or 0) if meta else 0
        rows = [(rq, {k: fv for k, v in r.items() if k != "rq" and (fv := _f(v)) is not None})
                for r in _rs_rows(tables) if (rq := _date(r.get("rq")))]
        return rows, nh
    def bank_metrics(self, ts_code: str) -> Optional[Dict[str, Any]]:
        code, mkt = to_tdx(ts_code)
        with TdxClient(timeout=self.timeout) as tdx:
            sec = next((x for x in tdx.company_info.category(code, mkt) if "财务分析" in (x.name or "")), None)
            text = tdx.company_info.content(code, mkt, sec.filename, sec.start, sec.length) if sec else None
        if not sec:
            return None
        self.calls += 1
        time.sleep(self.interval)
        return parse_bank_text(text or "")

def parse_bank_text(text: str) -> Optional[Dict[str, Any]]:
    if not text or "银行专项指标" not in text:
        return None
    out: Dict[str, Any] = {}
    for ln in text.splitlines():
        parts = [p.strip() for p in ln.split("│")] if ("┌" not in ln and "┬" not in ln) else []
        if len(parts) >= 3 and parts[1] in _BANK_LABELS and (vals := [p for p in parts[2:] if p]):
            out[_BANK_LABELS[parts[1]]] = _f(vals[0].replace("%", ""))
    if len(out) < 4:
        return None
    m = re.search(r"【6\.银行专项指标】[\s\S]{0,800}?(20\d{2}-\d{2}-\d{2})", text)
    return {**out, "rq": m.group(1) if m else None}

def _series(rows: List[Tuple[str, Dict[str, Any]]], key: str) -> Dict[str, Optional[float]]:
    return {r[0]: r[1].get(key) for r in rows}

def _ttm(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    cur = series.get(rq)
    if cur is None or rq[5:7] == "12":
        return cur
    py, md = str(int(rq[:4]) - 1), rq[5:]
    pa, ps = series.get(f"{py}-12-31"), series.get(f"{py}-{md}")
    return None if (pa is None or ps is None) else cur + pa - ps

def parse_dps(plan: str) -> Optional[float]:
    if not plan or "不分配" in plan or "不派" in plan:
        return None
    m = re.search(r"派\s*([\d.]+)\s*元", plan)
    return (v / 10.0) if (m and (v := safe_float(m.group(1))) is not None) else None
