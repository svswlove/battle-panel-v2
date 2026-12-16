# -*- coding: utf-8 -*-
"""外盘多源纯解析与实时缝合辅助模块（零网络库导入，严格遵守 R6_FORBIDDEN_QUOTE）。"""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

TZ_BJT = timezone(timedelta(hours=8))

TENCENT_US_URL_TPL = "https://web.ifzq.gtimg.cn/appstock/app/usMinute/query?code={qcode}"
TENCENT_US_CODES: Dict[str, str] = {"^IXIC": "us.IXIC", "^GSPC": "us.INX", "^DJI": "us.DJI"}
ELTDX_US_CODES: Dict[str, str] = {"^DJI": "A_DJI", "^GSPC": "A_SPX", "^IXIC": "A_IXIC"}
ELTDX_FETCH_CODES: Tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")
ELTDX_KLINE_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "^DJI": ("A_DJI",),
    "^GSPC": ("A_SPX",),
    "^IXIC": ("A_IXIC",),
    "^N225": ("NK0Y", "C_NQJP"),
    "^KS11": ("D_NQKR",),
}
_ASIAN_ELTDX_CANDS: Dict[str, Tuple[str, ...]] = {"^N225": ("NK0Y", "C_NQJP"), "^KS11": ("D_NQKR",)}
_KLINE_FMTS = ("%Y%m%d %H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y%m%d %H:%M:%S")

_ROLLING_LOCK = threading.Lock()
_LIVE_ROLLING: Dict[str, Dict[str, Any]] = {}


def clear_rolling() -> None:
    """清空盘中实时滚动点缓存（随 clear_cache 一并调用）。"""
    with _ROLLING_LOCK:
        _LIVE_ROLLING.clear()


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _pos_num(v: Any) -> Optional[float]:
    f = _num(v)
    return f if (f is not None and f > 0.0) else None


def _pct(px: Optional[float], pre: Optional[float]) -> Optional[float]:
    return None if (px is None or pre is None or pre <= 0.0) else round((px - pre) / pre * 100.0, 3)


def _hm_to_minutes(hm: str) -> Optional[int]:
    s = str(hm or "").strip()
    if len(s) < 5 or s[2] != ":":
        return None
    try:
        hh, mm = int(s[:2]), int(s[3:5])
    except ValueError:
        return None
    return hh * 60 + mm if (0 <= hh <= 23 and 0 <= mm <= 59) else None


def _err(sym: str, error: str) -> Dict[str, Any]:
    return {"ok": False, "code": sym, "error": error}


def _ok_bars(
    sym: str,
    name: str,
    source: str,
    bars: List[Tuple[int, float]],
    *,
    pre_close: Optional[float],
    last_price: Optional[float] = None,
    sess_start: Optional[int] = None,
    sess_end: Optional[int] = None,
    lunch_gap_min: int = 0,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ok": True, "code": sym, "name": name, "source": source,
        "pre_close": pre_close,
        "last_price": last_price if last_price is not None else bars[-1][1],
        "last_ts": bars[-1][0], "bars": bars,
        "sess_start": sess_start, "sess_end": sess_end,
        "lunch_gap_min": lunch_gap_min,
    }
    if extra:
        out.update(extra)
    return out


def parse_tencent_us_minute(
    sym: str, raw_text: str, spec: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """解析腾讯国内直连美股 1 分钟分时 JSON（us.IXIC / us.INX / us.DJI）。"""
    qcode = TENCENT_US_CODES.get(sym, "")
    name = (spec or {}).get("name") or sym
    try:
        doc = json.loads(raw_text)
    except (TypeError, ValueError) as exc:
        return _err(sym, f"tencent_json_error:{exc}")

    data_root = doc.get("data") if isinstance(doc, dict) else None
    item = data_root.get(qcode) if isinstance(data_root, dict) else None
    if not isinstance(item, dict):
        return _err(sym, "tencent_empty_item")

    qt_arr = ((item.get("qt") or {}).get(qcode)) if isinstance(item.get("qt"), dict) else None
    qt_arr = qt_arr if isinstance(qt_arr, list) else []
    pre_close = _pos_num(qt_arr[4]) if len(qt_arr) > 4 else None
    last_price = _pos_num(qt_arr[3]) if len(qt_arr) > 3 else None

    min_obj = item.get("data") if isinstance(item.get("data"), dict) else {}
    raw_date = str(min_obj.get("date") or "").strip()
    rows = min_obj.get("data") if isinstance(min_obj.get("data"), list) else []
    if len(raw_date) != 8 or not raw_date.isdigit() or not rows:
        return _err(sym, "tencent_no_bars")
    try:
        base_day = datetime.strptime(raw_date, "%Y%m%d").replace(tzinfo=TZ_BJT)
    except ValueError:
        return _err(sym, "tencent_bad_date")

    bars: List[Tuple[int, float]] = []
    for row in rows:
        parts = str(row or "").strip().split()
        if len(parts) < 2 or len(parts[0]) != 4 or not parts[0].isdigit():
            continue
        hh, mm = int(parts[0][:2]), int(parts[0][2:])
        px = _pos_num(parts[1])
        if px is not None and 0 <= hh <= 23 and 0 <= mm <= 59:
            bars.append((int((base_day + timedelta(hours=hh + 13, minutes=mm)).timestamp()), px))

    if not bars or pre_close is None:
        return _err(sym, "tencent_incomplete")
    bars.sort(key=lambda x: x[0])
    return _ok_bars(
        sym, name, "tencent", bars,
        pre_close=pre_close, last_price=last_price,
        sess_start=bars[0][0], sess_end=bars[0][0] + 390 * 60,
    )


def parse_eltdx_us_record(
    sym: str, raw_rec: Optional[Dict[str, Any]], spec: Optional[Dict[str, Any]], now_dt: datetime,
) -> Dict[str, Any]:
    """将 eltdx MacExClient 美股现货（A_DJI / A_SPX / A_IXIC）转换为标准分时结构。"""
    name = (spec or {}).get("name") or sym
    if not isinstance(raw_rec, dict):
        return _err(sym, "eltdx_missing")
    pre_close = _pos_num(raw_rec.get("pre_close"))
    pts = raw_rec.get("points") or []
    if pre_close is None or len(pts) < 10:
        return _err(sym, "eltdx_preopen_or_sparse")

    now_bjt = now_dt.astimezone(TZ_BJT)
    base_day = now_bjt.replace(hour=0, minute=0, second=0, microsecond=0)
    first_m = _hm_to_minutes(pts[0].get("t", ""))
    if first_m is None:
        return _err(sym, "eltdx_bad_time")
    start_day = base_day - timedelta(days=1) if (first_m >= 18 * 60 and now_bjt.hour < 21) else base_day

    bars: List[Tuple[int, float]] = []
    prev_m, day_offset = -1, 0
    for pt in pts:
        m, px = _hm_to_minutes(pt.get("t", "")), _pos_num(pt.get("price"))
        if m is None or px is None:
            continue
        if prev_m >= 0 and m + 60 < prev_m:
            day_offset += 1
        prev_m = m
        bars.append((int((start_day + timedelta(days=day_offset, minutes=m)).timestamp()), px))

    if len(bars) < 10:
        return _err(sym, "eltdx_insufficient_bars")
    return _ok_bars(
        sym, name, "eltdx", bars,
        pre_close=pre_close, last_price=_pos_num(raw_rec.get("last_price")),
        sess_start=bars[0][0], sess_end=bars[0][0] + 390 * 60,
    )


def parse_eltdx_asian_fallback(
    sym: str, ex_map: Dict[str, Dict[str, Any]], spec: Optional[Dict[str, Any]], now_dt: datetime,
) -> Dict[str, Any]:
    """Yahoo 不可用时，使用 eltdx MacExClient 构建日韩亚盘曲线兜底。"""
    candidates = _ASIAN_ELTDX_CANDS.get(sym)
    if not candidates:
        return _err(sym, "eltdx_unsupported")
    name = (spec or {}).get("name") or sym
    base_day = now_dt.astimezone(TZ_BJT).replace(hour=0, minute=0, second=0, microsecond=0)

    for ex_code in candidates:
        raw_rec = ex_map.get(ex_code)
        if not isinstance(raw_rec, dict):
            continue
        pre_close = _pos_num(raw_rec.get("pre_close"))
        pts = raw_rec.get("points") or []
        if pre_close is None or not pts:
            continue
        day_bars: List[Tuple[int, float]] = []
        for pt in pts:
            hm, px = str(pt.get("t") or "").strip(), _pos_num(pt.get("price"))
            m = _hm_to_minutes(hm) if (px is not None and "08:00" <= hm <= "15:00") else None
            if m is not None and px is not None:
                day_bars.append((int((base_day + timedelta(minutes=m)).timestamp()), px))
        if len(day_bars) >= 10:
            day_bars.sort(key=lambda x: x[0])
            return _ok_bars(
                sym, name, "eltdx", day_bars, pre_close=pre_close,
                sess_start=int((base_day + timedelta(hours=8)).timestamp()),
                sess_end=int((base_day + timedelta(hours=14, minutes=30)).timestamp()),
                extra={"ex_code": ex_code},
            )
    return _err(sym, "eltdx_asian_empty")


def record_rolling_point(code: str, date_str: str, hm: str, pct_val: float) -> List[Dict[str, Any]]:
    """记录盘中 0 秒实时采样点（按交易日隔离），返回该日升序点序列。"""
    if not (date_str and hm and "08:00" <= hm <= "15:00"):
        return []
    with _ROLLING_LOCK:
        bucket = _LIVE_ROLLING.get(code)
        if not bucket or bucket.get("date") != date_str:
            bucket = _LIVE_ROLLING[code] = {"date": date_str, "pts": {}}
        bucket["pts"][hm] = round(float(pct_val), 3)
        return [{"t": t, "pct": bucket["pts"][t]} for t in sorted(bucket["pts"])]


def stitch_sina_realtime(
    asian_beijing: Dict[str, Any],
    meta_map: Dict[str, Dict[str, Any]],
    sina_map: Dict[str, Dict[str, Any]],
    now_dt: datetime,
) -> None:
    """将新浪 0 秒实时期货（hf_NQ）与日韩现货（b_NKY / b_KOSPI）最新值缝合到亚盘序列尾端。"""
    series = asian_beijing.get("series") if isinstance(asian_beijing, dict) else None
    if not isinstance(series, dict) or not sina_map:
        return
    target_date = str(asian_beijing.get("date") or now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d"))

    s_nq, e_nq = sina_map.get("NQ=F"), series.get("NQ=F")
    if isinstance(s_nq, dict) and s_nq.get("ok") and isinstance(e_nq, dict) and s_nq.get("pct") is not None:
        s_pct, s_px, s_pre = float(s_nq["pct"]), s_nq.get("price"), s_nq.get("pre_close")
        s_hm = str(s_nq.get("asof") or "").strip()[:5]
        s_date = str(s_nq.get("date") or target_date).strip()[:10]
        pts = list(e_nq.get("points") or [])
        last_hm = str(pts[-1].get("t") or "") if pts else ""
        if s_date == target_date and "08:00" <= s_hm <= "15:00":
            rolling = record_rolling_point("NQ=F", target_date, s_hm, s_pct)
            if pts:
                if s_hm > last_hm:
                    pts.append({"t": s_hm, "pct": round(s_pct, 3)})
                elif s_hm == last_hm:
                    pts[-1] = {"t": s_hm, "pct": round(s_pct, 3)}
                else:
                    s_hm = ""
            elif rolling:
                pts = rolling
                e_nq.update(snapshot_only=False, status="ok", stale_reason="")
            e_nq["points"] = pts
        if s_hm or not pts:
            e_nq["last_price"] = round(float(s_px), 4) if s_px else e_nq.get("last_price")
            if s_pre:
                e_nq["pre_close"] = round(float(s_pre), 4)
            e_nq["last_pct"] = round(s_pct, 3)
            if s_hm:
                e_nq["asof"] = s_hm
            src = e_nq.get("source")
            e_nq["source"] = "yahoo+sina" if src == "yahoo" else ("sina" if src in ("none", "") else src)
            meta_map["NQ=F"] = {k: v for k, v in e_nq.items() if k != "points"}

    for code in ("^N225", "^KS11"):
        s_rec, e_rec = sina_map.get(code), series.get(code)
        if not (isinstance(s_rec, dict) and s_rec.get("ok") and isinstance(e_rec, dict) and e_rec.get("source") == "yahoo"):
            continue
        s_pct, s_px = s_rec.get("pct"), s_rec.get("price")
        s_hm = str(s_rec.get("asof") or "").strip()[:5]
        s_date = str(s_rec.get("date") or "").strip()[:10]
        pts = list(e_rec.get("points") or [])
        if s_pct is None or not s_hm or s_date != target_date or not pts:
            continue
        if "08:00" <= s_hm <= "15:00" and s_hm > str(pts[-1].get("t") or ""):
            pts.append({"t": s_hm, "pct": round(float(s_pct), 3)})
            e_rec.update(
                points=pts,
                last_price=round(float(s_px), 4) if s_px else e_rec.get("last_price"),
                last_pct=round(float(s_pct), 3),
                asof=s_hm,
                source="yahoo+sina",
            )
            meta_map[code] = {k: v for k, v in e_rec.items() if k != "points"}


def parse_eltdx_kline_bars(
    sym: str, raw_kl: Optional[Dict[str, Any]], spec: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """将 eltdx global_ex_kline 返回的 5m K 线转为标准 bars 列表。"""
    if not isinstance(raw_kl, dict) or not raw_kl.get("ok"):
        return _err(sym, "eltdx_kline_empty")
    bars: List[Tuple[int, float]] = []
    for item in raw_kl.get("bars") or ():
        if not isinstance(item, dict):
            continue
        t_raw = str(item.get("t") or item.get("datetime") or "").strip()
        px = _pos_num(item.get("c") if item.get("c") is not None else item.get("close"))
        if not t_raw or px is None:
            continue
        for fmt in _KLINE_FMTS:
            try:
                dt_parsed = datetime.strptime(t_raw[:19], fmt).replace(tzinfo=TZ_BJT)
                bars.append((int(dt_parsed.timestamp()), px))
                break
            except ValueError:
                continue
    if not bars:
        return _err(sym, "eltdx_kline_no_bars")
    bars.sort(key=lambda x: x[0])
    return _ok_bars(
        sym, (spec or {}).get("name") or sym, "eltdx", bars,
        pre_close=None, lunch_gap_min=int((spec or {}).get("lunch_gap_min") or 0),
    )
