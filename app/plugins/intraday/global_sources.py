# -*- coding: utf-8 -*-
"""外盘多源纯解析与实时缝合辅助模块（零网络库导入，严格遵守 R6_FORBIDDEN_QUOTE）。

覆盖：
- Tencent 国内直连美股 1 分钟曲线解析（``us.IXIC`` / ``us.INX`` / ``us.DJI``）；
- eltdx ``MacExClient``（7727 独立扩展通道）国际指数分时曲线归一（``A_DJI`` / ``A_SPX`` /
  ``A_IXIC`` / ``NK0Y`` / ``C_NQJP`` / ``D_NQKR``）；
- Sina 国内直连 0 秒实时期货（``hf_NQ``）与日韩现货（``b_NKY`` / ``b_KOSPI``）缝合及内存滚动缓存。
"""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

TZ_BJT = timezone(timedelta(hours=8))

TENCENT_US_URL_TPL = "https://web.ifzq.gtimg.cn/appstock/app/usMinute/query?code={qcode}"
TENCENT_US_CODES: Dict[str, str] = {
    "^IXIC": "us.IXIC",
    "^GSPC": "us.INX",
    "^DJI": "us.DJI",
}
ELTDX_US_CODES: Dict[str, str] = {
    "^DJI": "A_DJI",
    "^GSPC": "A_SPX",
    "^IXIC": "A_IXIC",
}
ELTDX_FETCH_CODES: Tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")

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
    if px is None or pre is None or pre <= 0.0:
        return None
    return round((px - pre) / pre * 100.0, 3)


def _hm_to_minutes(hm: str) -> Optional[int]:
    s = str(hm or "").strip()
    if len(s) < 5 or s[2] != ":":
        return None
    try:
        hh = int(s[:2])
        mm = int(s[3:5])
    except ValueError:
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def parse_tencent_us_minute(
    sym: str,
    raw_text: str,
    spec: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """解析腾讯国内直连美股 1 分钟分时 JSON（us.IXIC / us.INX / us.DJI）。"""
    qcode = TENCENT_US_CODES.get(sym, "")
    name = (spec or {}).get("name") or sym
    try:
        doc = json.loads(raw_text)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "code": sym, "error": f"tencent_json_error:{exc}"}

    data_root = doc.get("data") if isinstance(doc, dict) else None
    item = data_root.get(qcode) if isinstance(data_root, dict) else None
    if not isinstance(item, dict):
        return {"ok": False, "code": sym, "error": "tencent_empty_item"}

    qt_arr = ((item.get("qt") or {}).get(qcode)) if isinstance(item.get("qt"), dict) else None
    qt_arr = qt_arr if isinstance(qt_arr, list) else []
    pre_close = _pos_num(qt_arr[4]) if len(qt_arr) > 4 else None
    last_price = _pos_num(qt_arr[3]) if len(qt_arr) > 3 else None

    min_obj = item.get("data") if isinstance(item.get("data"), dict) else {}
    raw_date = str(min_obj.get("date") or "").strip()
    rows = min_obj.get("data") if isinstance(min_obj.get("data"), list) else []
    if len(raw_date) != 8 or not raw_date.isdigit() or not rows:
        return {"ok": False, "code": sym, "error": "tencent_no_bars"}

    try:
        base_day = datetime.strptime(raw_date, "%Y%m%d").replace(tzinfo=TZ_BJT)
    except ValueError:
        return {"ok": False, "code": sym, "error": "tencent_bad_date"}

    # 腾讯美股分时时间戳为美东 HHMM（0930..1600），统一按顺序构造 1 分钟时间戳用于 241 格归一化
    bars: List[Tuple[int, float]] = []
    for row in rows:
        parts = str(row or "").strip().split()
        if len(parts) < 2 or len(parts[0]) != 4 or not parts[0].isdigit():
            continue
        hh, mm = int(parts[0][:2]), int(parts[0][2:])
        px = _pos_num(parts[1])
        if px is None or not (0 <= hh <= 23 and 0 <= mm <= 59):
            continue
        dt_bjt = base_day + timedelta(hours=hh + 13, minutes=mm)
        bars.append((int(dt_bjt.timestamp()), px))

    if not bars or pre_close is None:
        return {"ok": False, "code": sym, "error": "tencent_incomplete"}
    bars.sort(key=lambda x: x[0])
    if last_price is None:
        last_price = bars[-1][1]

    return {
        "ok": True,
        "code": sym,
        "name": name,
        "source": "tencent",
        "pre_close": pre_close,
        "last_price": last_price,
        "last_ts": bars[-1][0],
        "bars": bars,
        "sess_start": bars[0][0],
        "sess_end": bars[0][0] + 390 * 60,
        "lunch_gap_min": 0,
    }


def parse_eltdx_us_record(
    sym: str,
    raw_rec: Optional[Dict[str, Any]],
    spec: Optional[Dict[str, Any]],
    now_dt: datetime,
) -> Dict[str, Any]:
    """将 eltdx MacExClient 美股现货（A_DJI / A_SPX / A_IXIC）转换为标准分时结构。"""
    name = (spec or {}).get("name") or sym
    if not isinstance(raw_rec, dict):
        return {"ok": False, "code": sym, "error": "eltdx_missing"}
    pre_close = _pos_num(raw_rec.get("pre_close"))
    pts = raw_rec.get("points") or []
    # 美股盘前清零期可能仅剩 1 个点或 close=0，点数不足 10 时自动让位给腾讯国内直连
    if pre_close is None or len(pts) < 10:
        return {"ok": False, "code": sym, "error": "eltdx_preopen_or_sparse"}

    now_bjt = now_dt.astimezone(TZ_BJT)
    base_day = now_bjt.replace(hour=0, minute=0, second=0, microsecond=0)
    # 若首点在夜间（>=20:00 BJT），且当前在白天/傍晚，说明属于前夜开盘
    first_m = _hm_to_minutes(pts[0].get("t", ""))
    if first_m is None:
        return {"ok": False, "code": sym, "error": "eltdx_bad_time"}
    if first_m >= 18 * 60 and now_bjt.hour < 21:
        start_day = base_day - timedelta(days=1)
    else:
        start_day = base_day

    bars: List[Tuple[int, float]] = []
    prev_m = -1
    day_offset = 0
    for pt in pts:
        m = _hm_to_minutes(pt.get("t", ""))
        px = _pos_num(pt.get("price"))
        if m is None or px is None:
            continue
        if prev_m >= 0 and m + 60 < prev_m:
            day_offset += 1
        prev_m = m
        dt = start_day + timedelta(days=day_offset, minutes=m)
        bars.append((int(dt.timestamp()), px))

    if len(bars) < 10:
        return {"ok": False, "code": sym, "error": "eltdx_insufficient_bars"}
    last_price = _pos_num(raw_rec.get("last_price")) or bars[-1][1]
    return {
        "ok": True,
        "code": sym,
        "name": name,
        "source": "eltdx",
        "pre_close": pre_close,
        "last_price": last_price,
        "last_ts": bars[-1][0],
        "bars": bars,
        "sess_start": bars[0][0],
        "sess_end": bars[0][0] + 390 * 60,
        "lunch_gap_min": 0,
    }


def parse_eltdx_asian_fallback(
    sym: str,
    ex_map: Dict[str, Dict[str, Any]],
    spec: Optional[Dict[str, Any]],
    now_dt: datetime,
) -> Dict[str, Any]:
    """Yahoo 不可用时，使用 eltdx MacExClient（NK0Y / C_NQJP / D_NQKR）构建日韩亚盘曲线兜底。"""
    name = (spec or {}).get("name") or sym
    if sym == "^N225":
        candidates = ("NK0Y", "C_NQJP")
    elif sym == "^KS11":
        candidates = ("D_NQKR",)
    else:
        return {"ok": False, "code": sym, "error": "eltdx_unsupported"}

    now_bjt = now_dt.astimezone(TZ_BJT)
    base_day = now_bjt.replace(hour=0, minute=0, second=0, microsecond=0)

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
            hm = str(pt.get("t") or "").strip()
            px = _pos_num(pt.get("price"))
            if px is None or not ("08:00" <= hm <= "15:00"):
                continue
            m = _hm_to_minutes(hm)
            if m is None:
                continue
            dt = base_day + timedelta(minutes=m)
            day_bars.append((int(dt.timestamp()), px))
        if len(day_bars) < 10:
            continue
        day_bars.sort(key=lambda x: x[0])
        last_price = day_bars[-1][1]
        return {
            "ok": True,
            "code": sym,
            "name": name,
            "source": "eltdx",
            "ex_code": ex_code,
            "pre_close": pre_close,
            "last_price": last_price,
            "last_ts": day_bars[-1][0],
            "bars": day_bars,
            "sess_start": int((base_day + timedelta(hours=8)).timestamp()),
            "sess_end": int((base_day + timedelta(hours=14, minutes=30)).timestamp()),
            "lunch_gap_min": 0,
        }

    return {"ok": False, "code": sym, "error": "eltdx_asian_empty"}


def record_rolling_point(code: str, date_str: str, hm: str, pct_val: float) -> List[Dict[str, Any]]:
    """记录盘中 0 秒实时采样点（按交易日隔离），返回该日升序点序列。"""
    if not (date_str and hm and "08:00" <= hm <= "15:00"):
        return []
    with _ROLLING_LOCK:
        bucket = _LIVE_ROLLING.get(code)
        if not bucket or bucket.get("date") != date_str:
            bucket = {"date": date_str, "pts": {}}
            _LIVE_ROLLING[code] = bucket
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

    # 1. NQ=F：消除 Yahoo CME 10 分钟延迟，用新浪 0 秒实时 hf_NQ 锚定尾端
    s_nq = sina_map.get("NQ=F")
    e_nq = series.get("NQ=F")
    if isinstance(s_nq, dict) and s_nq.get("ok") and isinstance(e_nq, dict):
        s_pct = s_nq.get("pct")
        s_px = s_nq.get("price")
        s_pre = s_nq.get("pre_close")
        s_hm = str(s_nq.get("asof") or "").strip()[:5]
        s_date = str(s_nq.get("date") or target_date).strip()[:10]
        if s_pct is not None:
            pts = list(e_nq.get("points") or [])
            last_hm = str(pts[-1].get("t") or "") if pts else ""
            # 仅在盘中同日且新浪时间戳不晚于既有尾端时缝合，或已有序列为空/夜盘实时更新时覆盖
            if s_date == target_date and "08:00" <= s_hm <= "15:00":
                rolling = record_rolling_point("NQ=F", target_date, s_hm, float(s_pct))
                if pts:
                    if s_hm > last_hm:
                        pts.append({"t": s_hm, "pct": round(float(s_pct), 3)})
                    elif s_hm == last_hm:
                        pts[-1] = {"t": s_hm, "pct": round(float(s_pct), 3)}
                    else:
                        # 既有曲线时间更新于新浪快照（例如收盘 15:00 已有完整点），不倒退覆盖
                        s_hm = ""
                elif rolling:
                    pts = rolling
                    e_nq["snapshot_only"] = False
                    e_nq["status"] = "ok"
                    e_nq["stale_reason"] = ""
                e_nq["points"] = pts
            if s_hm or not pts:
                e_nq["last_price"] = round(float(s_px), 4) if s_px else e_nq.get("last_price")
                if s_pre:
                    e_nq["pre_close"] = round(float(s_pre), 4)
                e_nq["last_pct"] = round(float(s_pct), 3)
                if s_hm:
                    e_nq["asof"] = s_hm
                if e_nq.get("source") == "yahoo":
                    e_nq["source"] = "yahoo+sina"
                elif e_nq.get("source") in ("none", ""):
                    e_nq["source"] = "sina"
                meta_map["NQ=F"] = {k: v for k, v in e_nq.items() if k != "points"}

    # 2. ^N225 / ^KS11：仅对 Yahoo 官方现货曲线（如 KOSPI 14:00 截断）缝合新浪官方现货收盘点，不混拼 eltdx 代理指数
    for code in ("^N225", "^KS11"):
        s_rec = sina_map.get(code)
        e_rec = series.get(code)
        if not (isinstance(s_rec, dict) and s_rec.get("ok") and isinstance(e_rec, dict)):
            continue
        if e_rec.get("source") != "yahoo":
            continue
        s_pct = s_rec.get("pct")
        s_px = s_rec.get("price")
        s_hm = str(s_rec.get("asof") or "").strip()[:5]
        s_date = str(s_rec.get("date") or "").strip()[:10]
        if s_pct is None or not s_hm or s_date != target_date:
            continue
        pts = list(e_rec.get("points") or [])
        if pts and "08:00" <= s_hm <= "15:00" and s_hm > str(pts[-1].get("t") or ""):
            pts.append({"t": s_hm, "pct": round(float(s_pct), 3)})
            e_rec["points"] = pts
            e_rec["last_price"] = round(float(s_px), 4) if s_px else e_rec.get("last_price")
            e_rec["last_pct"] = round(float(s_pct), 3)
            e_rec["asof"] = s_hm
            if e_rec.get("source") == "yahoo":
                e_rec["source"] = "yahoo+sina"
            meta_map[code] = {k: v for k, v in e_rec.items() if k != "points"}


ELTDX_KLINE_CANDIDATES: Dict[str, Tuple[str, ...]] = {
    "^DJI": ("A_DJI",),
    "^GSPC": ("A_SPX",),
    "^IXIC": ("A_IXIC",),
    "^N225": ("NK0Y", "C_NQJP"),
    "^KS11": ("D_NQKR",),
}


def parse_eltdx_kline_bars(
    sym: str,
    raw_kl: Optional[Dict[str, Any]],
    spec: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """将 eltdx global_ex_kline 返回的 5m K 线转为标准 bars 列表（用于 Yahoo 不可用时的历史兜底）。"""
    name = (spec or {}).get("name") or sym
    if not isinstance(raw_kl, dict) or not raw_kl.get("ok"):
        return {"ok": False, "code": sym, "error": "eltdx_kline_empty"}
    raw_bars = raw_kl.get("bars") or []
    bars: List[Tuple[int, float]] = []
    for item in raw_bars:
        if not isinstance(item, dict):
            continue
        t_raw = str(item.get("t") or item.get("datetime") or "").strip()
        px = _pos_num(item.get("c") if item.get("c") is not None else item.get("close"))
        if not t_raw or px is None:
            continue
        dt_parsed: Optional[datetime] = None
        for fmt in ("%Y%m%d %H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y%m%d %H:%M:%S"):
            try:
                dt_parsed = datetime.strptime(t_raw[:19], fmt).replace(tzinfo=TZ_BJT)
                break
            except ValueError:
                continue
        if dt_parsed is not None:
            bars.append((int(dt_parsed.timestamp()), px))
    if not bars:
        return {"ok": False, "code": sym, "error": "eltdx_kline_no_bars"}
    bars.sort(key=lambda x: x[0])
    return {
        "ok": True,
        "code": sym,
        "name": name,
        "source": "eltdx",
        "pre_close": None,
        "last_price": bars[-1][1],
        "last_ts": bars[-1][0],
        "bars": bars,
        "sess_start": None,
        "sess_end": None,
        "lunch_gap_min": int((spec or {}).get("lunch_gap_min") or 0),
    }

