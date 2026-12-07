# -*- coding: utf-8 -*-
"""sector 分钟级 AMV 端点实现（amv_minute.db）。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")

MINUTE_DISABLED_NOTICE = "amv_minute.db 已停更未启用（生产者未接盘后链）"


def _minute_db(ctx: Any) -> Any:
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        return getter(_store.MINUTE_DB)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (_store.MINUTE_DB, exc))


def _minute_dates(conn: Any, owner: Any = None) -> List[str]:
    return [r["date"] for r in _store._fetch(
        conn, "SELECT DISTINCT date FROM sector_minute ORDER BY date DESC", owner=owner)]


def _minute_base_share(conn_m: Any, conn_d: Any, date8: str, code: str, level: str,
                       period: int, owner: Any = None) -> Optional[float]:
    d8 = date8 if len(date8) == 8 else date8.replace("-", "")
    dash = "%s-%s-%s" % (d8[:4], d8[4:6], d8[6:])
    rows = _store._fetch(
        conn_d,
        "SELECT date, share FROM sector_daily WHERE level=? AND code=? AND date<=? ORDER BY date DESC",
        (level, code, dash), owner=owner,
    )
    if len(rows) > period:
        return float(rows[period]["share"])
    if rows:
        return float(rows[-1]["share"])
    return None


def build_minute_rank(ctx: Any, date: Optional[str], level: str, n: int,
                      owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        if not date:
            date = _store._fetch(conn, "SELECT MAX(date) AS d FROM sector_minute", owner=owner)[0]["d"]
            if not date:
                return {"error": "无分钟数据"}
        d8 = date.replace("-", "")
        latest = _store._fetch(conn, "SELECT MAX(hhmm) AS h FROM sector_minute WHERE date=? AND level=?",
                               (d8, level), owner=owner)
        latest = latest[0]["h"] if latest else None
        if not latest:
            return {"error": "无 %s %s 分钟数据" % (d8, level)}
        rows = _store._fetch(conn, "SELECT code, name, amv, share FROM sector_minute "
                                   "WHERE date=? AND hhmm=? AND level=? ORDER BY amv DESC LIMIT ?",
                             (d8, latest, level, n), owner=owner)
    return {"date": d8, "hhmm": latest, "level": level,
            "disabled": True, "notice": MINUTE_DISABLED_NOTICE,
            "rows": [{"code": r["code"], "name": r["name"],
                      "amv": round(r["amv"], 0) if r["amv"] is not None else None,
                      "share": round(r["share"], 6) if r["share"] is not None else None} for r in rows]}


def build_minute_series(ctx: Any, code: str, level: str, date: Optional[str],
                        period: int, owner: Any = None) -> Dict[str, Any]:
    if not code:
        raise HTTPException(status_code=400, detail="缺 code 参数")
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        if not date:
            date = _store._fetch(conn, "SELECT MAX(date) AS d FROM sector_minute", owner=owner)[0]["d"]
        d8 = str(date).replace("-", "")
        rows = _store._fetch(conn, "SELECT hhmm, amv, share, name FROM sector_minute "
                                   "WHERE date=? AND code=? AND level=? ORDER BY hhmm",
                             (d8, code, level), owner=owner)
    if not rows:
        return {"error": "无 %s %s 分钟数据" % (code, d8)}
    name = rows[0].get("name") or code
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn_d:
        base = _minute_base_share(None, conn_d, d8, code, level, period, owner=owner)
    series = [{
        "hhmm": r["hhmm"],
        "amv": round(r["amv"], 0) if r["amv"] is not None else None,
        "share": round(r["share"], 6) if r["share"] is not None else None,
        "d_share": round((r["share"] - base) * 100, 4)
                   if (base is not None and r["share"] is not None) else None,
    } for r in rows]
    return {"code": code, "name": name, "date": d8, "level": level,
            "period": period, "base_share": base, "series": series,
            "disabled": True, "notice": MINUTE_DISABLED_NOTICE}


def build_minute_multi(ctx: Any, codes: List[str], level: str, date: Optional[str],
                       period: int, owner: Any = None) -> Dict[str, Any]:
    if not codes:
        raise HTTPException(status_code=400, detail="缺 codes 参数")
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        if not date:
            date = _store._fetch(conn, "SELECT MAX(date) AS d FROM sector_minute", owner=owner)[0]["d"]
        d8 = str(date).replace("-", "")
        out: Dict[str, Any] = {}
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn_d:
            for code in codes:
                rows = _store._fetch(conn, "SELECT hhmm, amv, share, name FROM sector_minute "
                                           "WHERE date=? AND code=? AND level=? ORDER BY hhmm",
                                     (d8, code, level), owner=owner)
                if not rows:
                    continue
                base = _minute_base_share(None, conn_d, d8, code, level, period, owner=owner)
                out[code] = {
                    "name": rows[0].get("name") or code,
                    "base_share": base,
                    "data": [{
                        "hhmm": r["hhmm"],
                        "amv": round(r["amv"], 0) if r["amv"] is not None else None,
                        "share": round(r["share"], 6) if r["share"] is not None else None,
                        "d_share": round((r["share"] - base) * 100, 4)
                                   if (base is not None and r["share"] is not None) else None,
                    } for r in rows],
                }
    return {"date": d8, "level": level, "period": period, "series": out,
            "disabled": True, "notice": MINUTE_DISABLED_NOTICE}


def build_minute_dates(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.MINUTE_DB, owner=owner) as conn:
        return {"dates": _minute_dates(conn, owner=owner),
                "disabled": True, "notice": MINUTE_DISABLED_NOTICE}
