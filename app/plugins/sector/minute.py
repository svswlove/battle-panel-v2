# -*- coding: utf-8 -*-
"""sector 分钟级 AMV 端点实现（amv_minute.db）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
MINUTE_DISABLED_NOTICE = "amv_minute.db 已停更未启用（生产者未接盘后链）"
_DISABLED = {"disabled": True, "notice": MINUTE_DISABLED_NOTICE}


def _minute_date8(conn: Any, date: Optional[str], owner: Any = None) -> Optional[str]:
    if not date:
        date = _store._fetch(conn, "SELECT MAX(date) AS d FROM sector_minute", owner=owner)[0]["d"]
    return str(date).replace("-", "") if date else None


def _minute_base_share(conn_m: Any, conn_d: Any, date8: str, code: str, level: str, period: int, owner: Any = None) -> Optional[float]:
    d8 = date8 if len(date8) == 8 else date8.replace("-", "")
    rows = _store._fetch(conn_d, "SELECT date, share FROM sector_daily WHERE level=? AND code=? AND date<=? ORDER BY date DESC",
                         (level, code, f"{d8[:4]}-{d8[4:6]}-{d8[6:]}"), owner=owner)
    return float(rows[period]["share"]) if len(rows) > period else (float(rows[-1]["share"]) if rows else None)


def _minute_points(rows: List[Dict[str, Any]], base: Optional[float]) -> List[Dict[str, Any]]:
    return [{"hhmm": r["hhmm"], "amv": round(r["amv"], 0) if r["amv"] is not None else None,
             "share": round(r["share"], 6) if r["share"] is not None else None,
             "d_share": round((r["share"] - base) * 100, 4) if (base is not None and r["share"] is not None) else None}
            for r in rows]


def build_minute_rank(ctx: Any, date: Optional[str], level: str, n: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        if not (d8 := _minute_date8(conn, date, owner=owner)):
            return {"error": "无分钟数据"}
        lat = _store._fetch(conn, "SELECT MAX(hhmm) AS h FROM sector_minute WHERE date=? AND level=?", (d8, level), owner=owner)
        if not (latest := lat[0]["h"] if lat else None):
            return {"error": f"无 {d8} {level} 分钟数据"}
        rows = _store._fetch(conn, "SELECT code, name, amv, share FROM sector_minute "
                             "WHERE date=? AND hhmm=? AND level=? ORDER BY amv DESC LIMIT ?", (d8, latest, level, n), owner=owner)
    return {"date": d8, "hhmm": latest, "level": level, **_DISABLED,
            "rows": [{"code": r["code"], "name": r["name"], "amv": round(r["amv"], 0) if r["amv"] is not None else None,
                      "share": round(r["share"], 6) if r["share"] is not None else None} for r in rows]}


def build_minute_series(ctx: Any, code: str, level: str, date: Optional[str], period: int, owner: Any = None) -> Dict[str, Any]:
    if not code:
        raise HTTPException(status_code=400, detail="缺 code 参数")
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        d8 = _minute_date8(conn, date, owner=owner) or "None"
        rows = _store._fetch(conn, "SELECT hhmm, amv, share, name FROM sector_minute "
                             "WHERE date=? AND code=? AND level=? ORDER BY hhmm", (d8, code, level), owner=owner)
    if not rows:
        return {"error": f"无 {code} {d8} 分钟数据"}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn_d:
        base = _minute_base_share(None, conn_d, d8, code, level, period, owner=owner)
    return {"code": code, "name": rows[0].get("name") or code, "date": d8, "level": level,
            "period": period, "base_share": base, "series": _minute_points(rows, base), **_DISABLED}


def build_minute_multi(ctx: Any, codes: List[str], level: str, date: Optional[str], period: int, owner: Any = None) -> Dict[str, Any]:
    if not codes:
        raise HTTPException(status_code=400, detail="缺 codes 参数")
    out: Dict[str, Any] = {}
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn, _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn_d:
        d8 = _minute_date8(conn, date, owner=owner) or "None"
        for code in codes:
            rows = _store._fetch(conn, "SELECT hhmm, amv, share, name FROM sector_minute "
                                 "WHERE date=? AND code=? AND level=? ORDER BY hhmm", (d8, code, level), owner=owner)
            if rows:
                base = _minute_base_share(None, conn_d, d8, code, level, period, owner=owner)
                out[code] = {"name": rows[0].get("name") or code, "base_share": base, "data": _minute_points(rows, base)}
    return {"date": d8, "level": level, "period": period, "series": out, **_DISABLED}


def build_minute_dates(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        dates = [r["date"] for r in _store._fetch(conn, "SELECT DISTINCT date FROM sector_minute ORDER BY date DESC", owner=owner)]
    return {"dates": dates, **_DISABLED}
