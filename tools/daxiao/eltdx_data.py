# -*- coding: utf-8 -*-
"""eltdx 取数与本地库（收盘链专用，不属于面板插件）。

设计口径（2026-11-23 主人定）：
- 只走 eltdx：F10Client（7615 HTTP）+ TdxClient（7709 文本 F10，仅银行专项四项）。
- 接口不支持增量查询：每次刷新整段拉回，按 (code, interface, 日期/报告期) upsert；
  `fetch_log` 记录「今天已成功拉过」，同一天重跑（--only daxiao_obs）不重复打服务器。
- 失败保留旧数据 + 记错误；调用方据此把该维标 missing，不拿旧值冒充新值。
- 请求串行，间隔 ≥0.5s，timeout 3s，重试 1 次。
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from eltdx import F10Client, TdxClient
from eltdx.f10 import fields as _fields

#: T 编码模板（按 nhytype 选；eltdx 未导出公开常量，直接取私有字典并在此集中说明）
BALANCE_GENERAL = _fields._BALANCE_SHEET_GENERAL
BALANCE_BANK = _fields._BALANCE_SHEET_BANK
INCOME_GENERAL = _fields._INCOME_GENERAL
INCOME_BANK = _fields._INCOME_BANK
CASHFLOW_GENERAL = _fields._CASHFLOW_GENERAL
CASHFLOW_BANK = _fields._CASHFLOW_BANK


def to_tdx(ts_code: str) -> Tuple[str, str]:
    code, _, exch = ts_code.partition(".")
    return code, {"SH": "sh", "SZ": "sz", "BJ": "bj"}.get(exch.upper(), "sh")


def _f(v: Any) -> Optional[float]:
    try:
        if v is None or v == "" or v == "---":
            return None
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _date(s: Any) -> Optional[str]:
    d = str(s or "").strip()[:10]
    if len(d) == 8 and d.isdigit():
        return "%s-%s-%s" % (d[:4], d[4:6], d[6:])
    return d or None


class EltCache:
    """data/panel_v2/daxiao/cache/eltdx.sqlite：历史只存一份 + 当天已拉去重。"""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path))
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pepb(
              code TEXT, indicator TEXT, trade_date TEXT, value REAL, close REAL, fetched_at TEXT,
              PRIMARY KEY(code, indicator, trade_date));
            CREATE TABLE IF NOT EXISTS dividend(
              code TEXT, rq TEXT, announce TEXT, plan TEXT, eps REAL, roe REAL, payout REAL,
              ex_date TEXT, pay_date TEXT, status TEXT, raw TEXT, fetched_at TEXT,
              PRIMARY KEY(code, rq, plan));
            CREATE TABLE IF NOT EXISTS finance(
              code TEXT, report_type TEXT, rq TEXT, fields TEXT, nhytype INTEGER, fetched_at TEXT,
              PRIMARY KEY(code, report_type, rq));
            CREATE TABLE IF NOT EXISTS bank_metrics(
              code TEXT, rq TEXT, core_tier1 REAL, capital REAL, npl REAL, coverage REAL,
              raw TEXT, fetched_at TEXT, PRIMARY KEY(code, rq));
            CREATE TABLE IF NOT EXISTS fetch_log(
              code TEXT, interface TEXT, run_date TEXT, fetched_at TEXT, ok INTEGER, error TEXT,
              PRIMARY KEY(code, interface, run_date));
            """
        )

    def close(self) -> None:
        self.conn.close()

    # ---- fetch log ----
    def fetched_today(self, code: str, interface: str, run_date: str) -> bool:
        row = self.conn.execute(
            "select ok from fetch_log where code=? and interface=? and run_date=?",
            (code, interface, run_date)).fetchone()
        return bool(row and row[0])

    def last_ok(self, code: str, interface: str) -> Optional[str]:
        row = self.conn.execute(
            "select max(fetched_at) from fetch_log where code=? and interface=? and ok=1",
            (code, interface)).fetchone()
        return row[0] if row and row[0] else None

    def count_pepb_codes(self) -> int:
        row = self.conn.execute("select count(distinct code) from pepb").fetchone()
        return int(row[0] or 0)

    def failed_today(self, run_date: str) -> List[Tuple[str, str]]:
        return [(r[0], r[1]) for r in self.conn.execute(
            "select code, interface from fetch_log where run_date=? and ok=0", (run_date,))]

    def log(self, code: str, interface: str, run_date: str, ok: bool, error: Optional[str] = None) -> None:
        self.conn.execute(
            "insert or replace into fetch_log(code,interface,run_date,fetched_at,ok,error) values(?,?,?,?,?,?)",
            (code, interface, run_date, time.strftime("%Y-%m-%d %H:%M:%S"), 1 if ok else 0, error))
        self.conn.commit()

    # ---- pepb ----
    def put_pepb(self, code: str, indicator: str, rows: Iterable[Sequence[Any]], fetched_at: str,
                 replace: bool = True) -> int:
        rows = list(rows)
        if replace:
            self.conn.execute("delete from pepb where code=? and indicator=?", (code, indicator))
        self.conn.executemany(
            "insert or replace into pepb(code,indicator,trade_date,value,close,fetched_at) values(?,?,?,?,?,?)",
            [(code, indicator, r[0], r[1], r[2], fetched_at) for r in rows])
        self.conn.commit()
        return len(rows)

    def get_pepb(self, code: str, indicator: str) -> List[Tuple[str, float, Optional[float]]]:
        rows = self.conn.execute(
            "select trade_date,value,close from pepb where code=? and indicator=? order by trade_date",
            (code, indicator)).fetchall()
        return [(r[0], r[1], r[2]) for r in rows if r[1] is not None]

    # ---- dividend ----
    def put_dividend(self, code: str, rows: Iterable[Dict[str, Any]], fetched_at: str) -> int:
        rows = list(rows)
        self.conn.execute("delete from dividend where code=?", (code,))
        self.conn.executemany(
            "insert or replace into dividend(code,rq,announce,plan,eps,roe,payout,ex_date,pay_date,status,raw,fetched_at) "
            "values(?,?,?,?,?,?,?,?,?,?,?,?)",
            [(code, r["rq"], r["announce"], r["plan"], r["eps"], r["roe"], r["payout"],
              r["ex_date"], r["pay_date"], r["status"], r["raw"], fetched_at) for r in rows])
        self.conn.commit()
        return len(rows)

    def get_dividend(self, code: str) -> List[Dict[str, Any]]:
        cur = self.conn.execute(
            "select rq,announce,plan,eps,roe,payout,ex_date,pay_date,status,raw from dividend where code=? order by rq",
            (code,))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---- finance ----
    def put_finance(self, code: str, report_type: str, rows: Iterable[Tuple[str, Dict[str, Any]]],
                    nhytype: int, fetched_at: str) -> int:
        rows = list(rows)
        self.conn.execute("delete from finance where code=? and report_type=?", (code, report_type))
        self.conn.executemany(
            "insert or replace into finance(code,report_type,rq,fields,nhytype,fetched_at) values(?,?,?,?,?,?)",
            [(code, report_type, rq, json.dumps(vals, ensure_ascii=False), nhytype, fetched_at) for rq, vals in rows])
        self.conn.commit()
        return len(rows)

    def get_finance(self, code: str, report_type: str) -> List[Tuple[str, Dict[str, Any], int]]:
        rows = self.conn.execute(
            "select rq,fields,nhytype from finance where code=? and report_type=? order by rq",
            (code, report_type)).fetchall()
        return [(rq, json.loads(vals), int(nh or 0)) for rq, vals, nh in rows]

    # ---- bank metrics ----
    def put_bank(self, code: str, rq: str, metrics: Dict[str, Any], fetched_at: str) -> None:
        self.conn.execute(
            "insert or replace into bank_metrics(code,rq,core_tier1,capital,npl,coverage,raw,fetched_at) values(?,?,?,?,?,?,?,?)",
            (code, rq, metrics.get("core_tier1"), metrics.get("capital"), metrics.get("npl"),
             metrics.get("coverage"), json.dumps(metrics, ensure_ascii=False), fetched_at))
        self.conn.commit()

    def get_bank(self, code: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "select rq,core_tier1,capital,npl,coverage,raw from bank_metrics where code=? order by rq desc limit 1",
            (code,)).fetchone()
        if not row:
            return None
        return {"rq": row[0], "core_tier1": row[1], "capital": row[2], "npl": row[3],
                "coverage": row[4], "raw": json.loads(row[5] or "{}")}


class EltClient:
    def __init__(self, interval: float = 0.5, timeout: float = 3.0):
        self.interval = interval
        self.f10 = F10Client(timeout=timeout)
        self.timeout = timeout
        self.calls = 0

    def _sleep(self) -> None:
        self.calls += 1
        time.sleep(self.interval)

    def call(self, fn, *args, **kwargs):
        last = None
        for attempt in range(2):
            try:
                return fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - 重试一次；失败由上层记 missing
                last = exc
                if attempt == 0:
                    time.sleep(1.0)
        raise RuntimeError("%s: %s" % (type(last).__name__, last))

    # ---- F10 HTTP ----
    def pepb(self, ts_code: str, indicator: str, page: int = 2,
             page_size: int = 1300) -> List[Tuple[str, float, Optional[float]]]:
        """PE/PB 日频 10Y：单页上限 1300，需 page1（2016-2022）+ page2（2022-2026）。

        page1 在 page_size>=1400 时经常 RemoteDisconnected/返回 0，1300 稳定。
        日常只拉 page2 合并到缓存，page1 的旧历史保留 → 仍是完整 10Y。
        """
        code, market = to_tdx(ts_code)
        resp = self.call(self.f10.stock_pepb_percentile, market + code, indicator=indicator,
                         window="10Y", page=page, page_size=page_size)
        self._sleep()
        tables = getattr(resp, "result_sets", None) or []
        if not tables:
            return []
        out = []
        for row in getattr(tables[0], "rows", None) or []:
            d = _date(row.get("N001"))
            v = _f(row.get("N002"))
            c = _f(row.get("N003"))
            if d and v is not None:
                out.append((d, v, c))
        return out

    def dividend(self, ts_code: str) -> List[Dict[str, Any]]:
        code, market = to_tdx(ts_code)
        resp = self.call(self.f10.dividend_financing, market + code, section="fh")
        self._sleep()
        tables = getattr(resp, "result_sets", None) or []
        out = []
        for row in (getattr(tables[0], "rows", None) or []) if tables else []:
            out.append({
                "rq": _date(row.get("rq")),
                "announce": _date(row.get("T003")),
                "plan": str(row.get("T004") or ""),
                "eps": _f(row.get("T006")),
                "roe": _f(row.get("T026")),
                "payout": _f(row.get("glzfl")),
                "ex_date": _date(row.get("T021")),
                "pay_date": _date(row.get("T023")),
                "status": str(row.get("T036") or ""),
                "raw": json.dumps({k: row.get(k) for k in row.keys()}, ensure_ascii=False, default=str),
            })
        return out

    def finance(self, ts_code: str, report_type: str) -> Tuple[List[Tuple[str, Dict[str, Any]]], int]:
        code, market = to_tdx(ts_code)
        resp = self.call(self.f10.finance_report, market + code, report_type)
        self._sleep()
        tables = getattr(resp, "result_sets", None) or []
        nhytype = 0
        if len(tables) > 1 and getattr(tables[1], "rows", None):
            nhytype = int(_f(tables[1].rows[0].get("nhytype")) or 0)
        rows = []
        for row in (getattr(tables[0], "rows", None) or []) if tables else []:
            rq = _date(row.get("rq"))
            if not rq:
                continue
            vals = {k: _f(v) for k, v in row.items() if k != "rq" and _f(v) is not None}
            rows.append((rq, vals))
        return rows, nhytype

    # ---- 7709 文本 F10（银行专项四项） ----
    def bank_metrics(self, ts_code: str) -> Optional[Dict[str, Any]]:
        code, market = to_tdx(ts_code)
        with TdxClient(timeout=self.timeout) as tdx:
            cats = tdx.company_info.category(code, market)
            sec = next((x for x in cats if "财务分析" in (x.name or "")), None)
            if not sec:
                return None
            text = tdx.company_info.content(code, market, sec.filename, sec.start, sec.length)
        self._sleep()
        return parse_bank_text(text or "")


_BANK_LABELS = {
    "核心一级资本充足率%": "core_tier1",
    "资本充足率%": "capital",
    "不良贷款率%": "npl",
    "不良贷款拨备覆盖率%": "coverage",
}


def parse_bank_text(text: str) -> Optional[Dict[str, Any]]:
    """从【6.银行专项指标】定宽表取最新一期四值。取不到返回 None（不填 0）。"""
    if not text or "银行专项指标" not in text:
        return None
    # 跳过目录行，从第一次出现“资本充足率%”的数据行开始
    lines = text.splitlines()
    out: Dict[str, Any] = {}
    rq = None
    for ln in lines:
        if "┌" in ln or "┬" in ln:
            continue
        parts = [p.strip() for p in ln.split("│")]
        if len(parts) < 3:
            continue
        label = parts[1]
        if label in _BANK_LABELS:
            vals = [p for p in parts[2:] if p]
            if not vals:
                continue
            out[_BANK_LABELS[label]] = _f(vals[0].replace("%", ""))
    if len(out) < 4:
        return None
    # 报告期：取表头最近一期（文本里【6】表头行形如 2026-09-30）
    m = re.search(r"【6\.银行专项指标】[\s\S]{0,800}?(20\d{2}-\d{2}-\d{2})", text)
    rq = m.group(1) if m else None
    out["rq"] = rq
    return out


# ---------------------------------------------------------------- 通用财报计算

def _series(rows: List[Tuple[str, Dict[str, Any]]], key: str) -> Dict[str, Optional[float]]:
    return {r[0]: r[1].get(key) for r in rows}


def _latest(rows: List[Tuple[str, Dict[str, Any]]], key: str, rq: str) -> Optional[float]:
    for r in reversed(rows):
        if r[0] == rq:
            return r[1].get(key)
    return None


def _ttm(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    """TTM = 最新累计 + 上年年报 − 上年同期累计；找不到同期返回 None。"""
    cur = series.get(rq)
    if cur is None:
        return None
    y, m, d = rq.split("-")
    if m == "12":
        return cur
    prev_year = str(int(y) - 1)
    prev_annual = series.get(prev_year + "-12-31")
    prev_same = series.get(prev_year + "-" + m + "-" + d)
    if prev_annual is None or prev_same is None:
        return None
    return cur + prev_annual - prev_same


def _annual_rows(rows: List[Tuple[str, Dict[str, Any]]], n: int = 6) -> List[Tuple[str, Dict[str, Any]]]:
    return [r for r in rows if r[0].endswith("-12-31")][-n:]


def _yoy(series: Dict[str, Optional[float]], rq: str) -> Optional[float]:
    cur = series.get(rq)
    if cur is None:
        return None
    y, m, d = rq.split("-")
    prev = series.get(str(int(y) - 1) + "-" + m + "-" + d)
    if prev is None or prev == 0:
        return None
    return (cur / prev - 1.0) * 100.0


def _cv(values: Sequence[Optional[float]]) -> Optional[float]:
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 3:
        return None
    mean = sum(vals) / len(vals)
    if abs(mean) < 1e-12:
        return None
    var = sum((v - mean) ** 2 for v in vals) / len(vals)
    return (var ** 0.5) / abs(mean)


def parse_dps(plan: str) -> Optional[float]:
    """从方案原文解析每股派息（税前）；「不分配」/无金额返回 None。"""
    if not plan:
        return None
    if "不分配" in plan or "不派" in plan:
        return None
    m = re.search(r"派\s*([\d.]+)\s*元", plan)
    if not m:
        return None
    try:
        return float(m.group(1)) / 10.0
    except ValueError:
        return None
