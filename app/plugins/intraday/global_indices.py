# -*- coding: utf-8 -*-
"""美日韩外盘分时代理：国内直连主源（eltdx 7727 + 腾讯美股分时 + 新浪 0 秒实时）+ Yahoo 官方日韩分时补全 + 30s TTL 缓存。

契约与约束：
- 严禁自导网络库（遵守 app/core/arch_guard.py R6_FORBIDDEN_QUOTE）；
  HTTP 传输一律通过依赖注入的 ``http_get``（默认 ``ctx.quotes.http_get_text``），
  eltdx 7727 独立扩展通道一律通过依赖注入的 ``ex_fetch``（默认 ``ctx.quotes.global_ex_ticks``）。
- ``ThreadPoolExecutor`` 并发拉取；单标超时/异常只标记该标 ``stale``/``error``，绝不拖垮整接口。
- 输出两套对齐好的百分比序列：
  1) ``asian_beijing``：北京时间 ``08:00–15:00``（标注 ``09:30–15:00`` A 股交易段），
     含 ``^N225``（日经225）、``^KS11``（韩国KOSPI）、``NQ=F``（纳指期货）；
  2) ``overnight_norm``：归一化到 ``0%–100%`` 交易日进度（241 格，与 A 股一一映射），
     含 ``^IXIC``（纳斯达克）、``^GSPC``（标普500）、``^DJI``（道琼斯）、``^N225``、``^KS11``。
"""
from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_GS = load_sibling_module(__file__, __package__ or "", "intraday", "global_sources")

TZ_BJT = timezone(timedelta(hours=8))
CACHE_TTL_S = 30.0
CACHE_TTL_POSTCLOSE_S = 300.0
CACHE_TTL_WEEKEND_S = 3600.0
STALE_MAX_S = 86400.0
CACHE_DISK_NAME = "global_indices_v1"
HTTP_TIMEOUT_S = 5.0
OVERNIGHT_SLOTS = 241

YAHOO_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?interval=1m&range={rng}"
YAHOO_HIST_URL_TPL = "https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?period1={p1}&period2={p2}&interval={iv}"
REPLAY_DISK_PREFIX = "global_indices_replay_v1_"
REPLAY_CACHE_MAX_DAYS = 16
SINA_URL = "https://hq.sinajs.cn/list=gb_ixic,gb_inx,gb_dji,b_NKY,b_KOSPI,znb_KOSPI,hf_NQ"
SINA_HEADERS = {"Referer": "https://finance.sina.com.cn/", "User-Agent": "Mozilla/5.0"}
YAHOO_HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

SYMBOLS: Tuple[Dict[str, Any], ...] = (
    {"code": "^N225", "name": "日经225", "encoded": "%5EN225", "range": "1d",
     "sina_key": "b_NKY", "sina_aliases": ("b_NKY", "int_nikkei"), "group": "asian", "lunch_gap_min": 60},
    {"code": "^KS11", "name": "韩国KOSPI", "encoded": "%5EKS11", "range": "1d",
     "sina_key": "b_KOSPI", "sina_aliases": ("b_KOSPI", "znb_KOSPI"), "group": "asian", "lunch_gap_min": 0},
    {"code": "NQ=F", "name": "纳指期货", "encoded": "NQ%3DF", "range": "5d",
     "sina_key": "hf_NQ", "sina_aliases": ("hf_NQ",), "group": "asian", "lunch_gap_min": 0},
    {"code": "^IXIC", "name": "纳斯达克", "encoded": "%5EIXIC", "range": "1d",
     "sina_key": "gb_ixic", "sina_aliases": ("gb_ixic",), "group": "us", "lunch_gap_min": 0},
    {"code": "^GSPC", "name": "标普500", "encoded": "%5EGSPC", "range": "1d",
     "sina_key": "gb_inx", "sina_aliases": ("gb_inx",), "group": "us", "lunch_gap_min": 0},
    {"code": "^DJI", "name": "道琼斯", "encoded": "%5EDJI", "range": "1d",
     "sina_key": "gb_dji", "sina_aliases": ("gb_dji",), "group": "us", "lunch_gap_min": 0},
)
SYMBOL_BY_CODE: Dict[str, Dict[str, Any]] = {s["code"]: s for s in SYMBOLS}
ASIAN_CODES: Tuple[str, ...] = ("^N225", "^KS11", "NQ=F")
OVERNIGHT_CODES: Tuple[str, ...] = ("^IXIC", "^GSPC", "^DJI", "^N225", "^KS11")

_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Any] = {"at": 0.0, "doc": None, "bg_refreshing": False}
_REPLAY_LOCK = threading.Lock()
_REPLAY_CACHE: Dict[str, Dict[str, Any]] = {}


def clear_cache() -> None:
    """清空进程内外盘 TTL 缓存、历史回放缓存与盘中实时滚动缓存（供单测隔离使用）。"""
    with _CACHE_LOCK:
        _CACHE["at"] = 0.0
        _CACHE["doc"] = None
        _CACHE["bg_refreshing"] = False
    with _REPLAY_LOCK:
        _REPLAY_CACHE.clear()
    _GS.clear_rolling()


def _effective_ttl(ctx: Any, now_dt: datetime) -> float:
    if ctx is None:
        return CACHE_TTL_S
    now_bjt = now_dt.astimezone(TZ_BJT)
    if (now_bjt.weekday() == 5 and now_bjt.hour >= 6) or now_bjt.weekday() == 6:
        return CACHE_TTL_WEEKEND_S
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "postclose", None) if tc is not None else None
    if callable(fn):
        try:
            if fn():
                return CACHE_TTL_POSTCLOSE_S
        except Exception:  # noqa: BLE001
            pass
    return CACHE_TTL_S


def _disk_read(ctx: Any) -> Optional[Tuple[float, Dict[str, Any]]]:
    reader = getattr(ctx, "cache_read", None) if ctx is not None else None
    if not callable(reader):
        return None
    try:
        raw = reader(CACHE_DISK_NAME)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict) or raw.get("v") != 1:
        return None
    doc = raw.get("doc")
    saved_ts = _num(raw.get("saved_ts"))
    if not isinstance(doc, dict) or not doc.get("ok") or saved_ts is None:
        return None
    return saved_ts, doc


def _disk_write(ctx: Any, doc: Dict[str, Any]) -> None:
    writer = getattr(ctx, "cache_write", None) if ctx is not None else None
    if not callable(writer):
        return
    try:
        writer(CACHE_DISK_NAME, {"v": 1, "saved_ts": time.time(), "doc": doc})
    except Exception:  # noqa: BLE001
        pass


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _pos_num(v: Any) -> Optional[float]:
    f = _num(v)
    return f if (f is not None and f > 0.0) else None


def _pct(px: Optional[float], pre: Optional[float]) -> Optional[float]:
    if px is None or pre is None or pre <= 0.0:
        return None
    return round((px - pre) / pre * 100.0, 3)


def _bjt_dt(ts_sec: float) -> datetime:
    return datetime.fromtimestamp(float(ts_sec), tz=TZ_BJT)


def _asian_slots() -> List[str]:
    """北京时间 08:00–15:00 全量 421 个分钟槽位。"""
    out: List[str] = []
    for m in range(8 * 60, 15 * 60 + 1):
        out.append("%02d:%02d" % (m // 60, m % 60))
    return out


def _extract_trading_period(meta: Dict[str, Any], bars: List[Tuple[int, float]]) -> Tuple[Optional[int], Optional[int]]:
    """从 Yahoo meta 提取与 bars 匹配的常规交易时段 (start_ts, end_ts)。"""
    if not bars:
        return None, None
    b0, b1 = bars[0][0], bars[-1][0]
    candidates: List[Tuple[int, int]] = []
    tp = meta.get("tradingPeriods")
    if isinstance(tp, list):
        for group in tp:
            items = group if isinstance(group, list) else [group]
            for it in items:
                if isinstance(it, dict) and it.get("start") and it.get("end"):
                    candidates.append((int(it["start"]), int(it["end"])))
    cur_reg = ((meta.get("currentTradingPeriod") or {}).get("regular"))
    if isinstance(cur_reg, dict) and cur_reg.get("start") and cur_reg.get("end"):
        candidates.append((int(cur_reg["start"]), int(cur_reg["end"])))
    for s, e in candidates:
        if e > s and b0 >= s - 3600 and b1 <= e + 3600:
            return s, e
    return None, None


def parse_yahoo_chart(sym: str, raw_text: str, spec: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """解析 Yahoo Finance v8 chart JSON → 标准化分时结构。"""
    spec = spec or SYMBOL_BY_CODE.get(sym, {"code": sym, "name": sym, "range": "1d"})
    try:
        doc = json.loads(raw_text)
    except (TypeError, ValueError) as exc:
        return {"ok": False, "code": sym, "error": f"json_error:{exc}"}

    chart = doc.get("chart") if isinstance(doc, dict) else None
    if not isinstance(chart, dict):
        return {"ok": False, "code": sym, "error": "invalid_chart_payload"}
    if chart.get("error"):
        err = chart["error"]
        msg = err.get("description") or err.get("code") or str(err) if isinstance(err, dict) else str(err)
        return {"ok": False, "code": sym, "error": f"yahoo_error:{msg}"}

    results = chart.get("result") or []
    if not results or not isinstance(results[0], dict):
        return {"ok": False, "code": sym, "error": "empty_result"}

    res = results[0]
    meta = res.get("meta") if isinstance(res.get("meta"), dict) else {}
    ts_list = res.get("timestamp") or []
    quote_list = ((res.get("indicators") or {}).get("quote") or [{}])
    closes = (quote_list[0].get("close") if quote_list and isinstance(quote_list[0], dict) else None) or []

    bars: List[Tuple[int, float]] = []
    for ts_val, c_val in zip(ts_list, closes):
        t = _num(ts_val)
        c = _pos_num(c_val)
        if t is not None and c is not None:
            bars.append((int(t), c))
    bars.sort(key=lambda x: x[0])

    if not bars:
        return {"ok": False, "code": sym, "error": "no_bars"}

    pre_close = _pos_num(meta.get("previousClose"))
    if pre_close is None:
        pre_close = _pos_num(meta.get("regularMarketPreviousClose"))
    if pre_close is None and spec.get("range", "1d") == "1d":
        pre_close = _pos_num(meta.get("chartPreviousClose"))
    if pre_close is None:
        pre_close = _pos_num(meta.get("chartPreviousClose"))

    last_price = _pos_num(meta.get("regularMarketPrice")) or bars[-1][1]
    sess_start, sess_end = _extract_trading_period(meta, bars)

    return {
        "ok": True,
        "code": sym,
        "name": spec.get("name") or sym,
        "source": "yahoo",
        "pre_close": pre_close,
        "last_price": last_price,
        "last_ts": bars[-1][0],
        "bars": bars,
        "sess_start": sess_start,
        "sess_end": sess_end,
        "lunch_gap_min": int(spec.get("lunch_gap_min") or 0),
    }


def parse_sina_snapshots(raw_text: str) -> Dict[str, Dict[str, Any]]:
    """解析 Sina Finance 行情快照文本（gb_*/b_NKY/b_KOSPI/int_nikkei/znb_KOSPI/hf_NQ）。"""
    out: Dict[str, Dict[str, Any]] = {}
    if not raw_text:
        return out
    key_to_code: Dict[str, str] = {}
    for s in SYMBOLS:
        for ak in s.get("sina_aliases") or (s["sina_key"],):
            key_to_code[ak] = s["code"]
    for line in str(raw_text).splitlines():
        line = line.strip()
        if not line.startswith("var hq_str_") or "=" not in line:
            continue
        lhs, rhs = line.split("=", 1)
        sina_key = lhs[len("var hq_str_"):].strip()
        code = key_to_code.get(sina_key)
        if not code:
            continue
        body = rhs.strip().rstrip(";").strip()
        if len(body) >= 2 and body[0] == '"' and body[-1] == '"':
            body = body[1:-1]
        if not body:
            continue
        parts = body.split(",")
        price: Optional[float] = None
        pre_close: Optional[float] = None
        pct_val: Optional[float] = None
        date_str = ""
        asof_str = ""

        if sina_key.startswith("gb_") and len(parts) >= 5:
            price = _pos_num(parts[1])
            pct_val = _num(parts[2])
            ts_txt = parts[3].strip()
            if len(ts_txt) >= 16:
                date_str = ts_txt[:10]
                asof_str = ts_txt[11:16]
            pre_close = _pos_num(parts[26]) if len(parts) > 26 else None
            if pre_close is None and price is not None and _num(parts[4]) is not None:
                cand = price - float(parts[4])
                pre_close = cand if cand > 0 else None
        elif sina_key in ("b_NKY", "b_KOSPI", "znb_KOSPI") and len(parts) >= 10:
            price = _pos_num(parts[1])
            pct_val = _num(parts[3])
            date_str = parts[6].strip()[:10]
            asof_str = parts[7].strip()[:5]
            pre_close = _pos_num(parts[9])
        elif sina_key == "int_nikkei" and len(parts) >= 4:
            # 仅兼容旧单测样本；若已有更新鲜的 b_NKY 则不覆盖
            if code in out:
                continue
            price = _pos_num(parts[1])
            chg = _num(parts[2])
            pct_val = _num(parts[3])
            if price is not None and chg is not None and price - chg > 0:
                pre_close = round(price - chg, 4)
        elif sina_key == "hf_NQ" and len(parts) >= 8:
            price = _pos_num(parts[0])
            pre_close = _pos_num(parts[7])
            asof_str = parts[6].strip()[:5]
            date_str = parts[12].strip()[:10] if len(parts) > 12 else ""

        if price is not None and pre_close is not None:
            pct_val = _pct(price, pre_close)
        if price is None and pct_val is None:
            continue
        # b_KOSPI 优先于 znb_KOSPI，若已由 b_KOSPI 填入则不覆写
        if code in out and sina_key == "znb_KOSPI":
            continue
        out[code] = {
            "ok": True,
            "code": code,
            "name": SYMBOL_BY_CODE[code]["name"],
            "source": "sina",
            "price": price,
            "pre_close": pre_close,
            "pct": pct_val,
            "date": date_str,
            "asof": asof_str,
        }
    return out


def _pick_asian_target_date(parsed: Dict[str, Dict[str, Any]], now_dt: datetime) -> str:
    """确定亚盘同轴目标北京时间日期（优先取 ^N225 / ^KS11 最新交易日）。"""
    dates: List[str] = []
    for code in ("^N225", "^KS11"):
        rec = parsed.get(code)
        if rec and rec.get("ok") and rec.get("bars"):
            dates.append(_bjt_dt(rec["bars"][-1][0]).strftime("%Y-%m-%d"))
    if dates:
        return max(dates)
    nq = parsed.get("NQ=F")
    if nq and nq.get("ok") and nq.get("bars"):
        for ts, _ in reversed(nq["bars"]):
            dt = _bjt_dt(ts)
            if "08:00" <= dt.strftime("%H:%M") <= "15:00":
                return dt.strftime("%Y-%m-%d")
    return now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d")


def _nq_pre_close_for_date(rec: Dict[str, Any], target_date: str, now_dt: datetime) -> Optional[float]:
    """NQ=F 昨收基线：交易日内直接用 meta.previousClose；回看历史日取当日 05:00–05:59 BJT 尾盘价兜底。"""
    bars: List[Tuple[int, float]] = rec.get("bars") or []
    last_bar_date = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d") if bars else ""
    now_bjt = now_dt.astimezone(TZ_BJT)
    now_hm = now_bjt.strftime("%H:%M")
    if target_date == last_bar_date or (
        now_bjt.strftime("%Y-%m-%d") == target_date or (now_hm < "06:00" and last_bar_date == target_date)
    ):
        if rec.get("pre_close"):
            return rec["pre_close"]
    # 若已跨入次日且查看前一交易日 08:00-15:00，找该日 04:50-05:59 BJT 最后一根 bar
    candidates = [
        c for ts, c in bars
        if _bjt_dt(ts).strftime("%Y-%m-%d") == target_date
        and "04:50" <= _bjt_dt(ts).strftime("%H:%M") <= "05:59"
    ]
    if candidates:
        return candidates[-1]
    return rec.get("pre_close")


def build_asian_beijing(
    parsed_yahoo: Dict[str, Dict[str, Any]],
    sina_map: Dict[str, Dict[str, Any]],
    now_dt: datetime,
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建北京时间 08:00–15:00 亚盘同轴序列与对应标的元数据。"""
    target_date = _pick_asian_target_date(parsed_yahoo, now_dt)
    slots = _asian_slots()
    series: Dict[str, Dict[str, Any]] = {}
    meta_out: Dict[str, Dict[str, Any]] = {}

    for code in ASIAN_CODES:
        spec = SYMBOL_BY_CODE[code]
        y = parsed_yahoo.get(code)
        s = sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars: List[Tuple[int, float]] = y["bars"]
            pre = _nq_pre_close_for_date(y, target_date, now_dt) if code == "NQ=F" else y.get("pre_close")
            by_hhmm: Dict[str, float] = {}
            sym_date = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d")
            last_px = y.get("last_price")
            last_hm = _bjt_dt(bars[-1][0]).strftime("%H:%M")
            for ts, close in bars:
                dt = _bjt_dt(ts)
                if dt.strftime("%Y-%m-%d") != target_date:
                    continue
                hm = dt.strftime("%H:%M")
                if "08:00" <= hm <= "15:00":
                    by_hhmm[hm] = close
            points: List[Dict[str, Any]] = []
            for hm in sorted(by_hhmm):
                p_val = _pct(by_hhmm[hm], pre)
                if p_val is not None:
                    points.append({"t": hm, "pct": p_val})
            if not points and s:
                last_pct = s.get("pct")
                last_px = s.get("price") or last_px
                pre = s.get("pre_close") or pre
                status = "stale"
                source = "sina"
                snap_only = True
                stale_reason = f"非目标日({sym_date})，展示快照"
            elif sym_date != target_date:
                last_pct = _pct(last_px, pre)
                status = "stale"
                source = str(y.get("source") or "yahoo")
                snap_only = False
                stale_reason = f"休市/非当日({sym_date})"
            else:
                last_px = by_hhmm[sorted(by_hhmm)[-1]] if by_hhmm else last_px
                last_pct = _pct(last_px, pre)
                status = "ok"
                source = str(y.get("source") or "yahoo")
                snap_only = False
                stale_reason = ""
                if by_hhmm:
                    last_hm = sorted(by_hhmm)[-1]
            entry = {
                "code": code,
                "name": spec["name"],
                "status": status,
                "source": source,
                "snapshot_only": snap_only,
                "date": sym_date,
                "asof": last_hm,
                "pre_close": round(pre, 4) if pre else None,
                "last_price": round(last_px, 4) if last_px else None,
                "last_pct": last_pct,
                "stale_reason": stale_reason,
                "error": "",
                "points": points,
            }
            series[code] = entry
            meta_out[code] = {k: v for k, v in entry.items() if k != "points"}
        elif s and s.get("ok"):
            entry = {
                "code": code,
                "name": spec["name"],
                "status": "stale",
                "source": "sina",
                "snapshot_only": True,
                "date": s.get("date") or target_date,
                "asof": s.get("asof") or "",
                "pre_close": s.get("pre_close"),
                "last_price": s.get("price"),
                "last_pct": s.get("pct"),
                "stale_reason": "Yahoo不可用，回退新浪快照",
                "error": (y or {}).get("error") or "yahoo_unavailable",
                "points": [],
            }
            series[code] = entry
            meta_out[code] = {k: v for k, v in entry.items() if k != "points"}
        else:
            err = (y or {}).get("error") or "fetch_failed"
            entry = {
                "code": code,
                "name": spec["name"],
                "status": "error",
                "source": "none",
                "snapshot_only": False,
                "date": "",
                "asof": "",
                "pre_close": None,
                "last_price": None,
                "last_pct": None,
                "stale_reason": "",
                "error": err,
                "points": [],
            }
            series[code] = entry
            meta_out[code] = {k: v for k, v in entry.items() if k != "points"}

    return {
        "start": "08:00",
        "end": "15:00",
        "a_share_start": "09:30",
        "a_share_end": "15:00",
        "lunch_start": "11:30",
        "lunch_end": "13:00",
        "date": target_date,
        "slots": slots,
        "series": series,
    }, meta_out


def _resample_session_to_241(
    bars: Sequence[Tuple[int, float]],
    pre_close: Optional[float],
    sess_start: Optional[int],
    sess_end: Optional[int],
    lunch_gap_min: int = 0,
) -> List[Optional[float]]:
    """把单交易日分钟序列按真实交易进度归一化到 241 格（0%–100%）。

    盘中未收盘时不把半日走势拉满 100%，而是按 ``实际已运行活跃分钟 / 预期全天活跃分钟``
    填到当前进度格，后续格保留 None；午休长间隔（如日经 1h 午休）自动折叠。
    """
    if not bars or not pre_close or pre_close <= 0.0:
        return [None] * OVERNIGHT_SLOTS

    # 压平盘中 >15min 的午休断档，只按真实交易耗时推进
    active_times: List[float] = [0.0]
    gap_total = 0.0
    for i in range(1, len(bars)):
        dt_s = float(bars[i][0] - bars[i - 1][0])
        if dt_s > 900.0:
            gap_total += (dt_s - 60.0)
            dt_s = 60.0
        active_times.append(active_times[-1] + max(0.0, dt_s))

    actual_span = active_times[-1]
    if actual_span <= 0.0:
        v0 = _pct(bars[0][1], pre_close)
        return [v0] + [None] * (OVERNIGHT_SLOTS - 1)

    expected_span = actual_span
    if sess_start is not None and sess_end is not None and sess_end > sess_start:
        sched_active = float(sess_end - sess_start) - float(max(0, lunch_gap_min) * 60)
        # 若最后一根 bar 距离收盘仍差 > 5 分钟，说明还在盘中，按计划全长分母映射
        if bars[-1][0] < sess_end - 300 and sched_active > actual_span:
            expected_span = sched_active

    fracs = [min(1.0, max(0.0, at / expected_span)) for at in active_times]
    pcts_raw = [_pct(c, pre_close) for _, c in bars]
    max_frac = fracs[-1]

    out: List[Optional[float]] = [None] * OVERNIGHT_SLOTS
    j = 0
    for i in range(OVERNIGHT_SLOTS):
        target_f = i / float(OVERNIGHT_SLOTS - 1)
        if target_f > max_frac + 1e-6:
            break
        while j + 1 < len(fracs) and fracs[j + 1] < target_f:
            j += 1
        if j + 1 >= len(fracs) or fracs[j + 1] <= fracs[j]:
            out[i] = pcts_raw[j]
        else:
            f0, f1 = fracs[j], fracs[j + 1]
            v0, v1 = pcts_raw[j], pcts_raw[j + 1]
            if v0 is not None and v1 is not None:
                w = max(0.0, min(1.0, (target_f - f0) / (f1 - f0)))
                out[i] = round(v0 + (v1 - v0) * w, 3)
            else:
                out[i] = v0 if v0 is not None else v1
    return out


def build_overnight_norm(
    parsed_yahoo: Dict[str, Dict[str, Any]],
    sina_map: Dict[str, Dict[str, Any]],
    existing_meta: Dict[str, Dict[str, Any]],
) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """构建 0%–100% 交易日进度归一化序列（241 格，与 A 股一一映射）。"""
    progress_pct = [round(i * 100.0 / float(OVERNIGHT_SLOTS - 1), 2) for i in range(OVERNIGHT_SLOTS)]
    series: Dict[str, Dict[str, Any]] = {}
    meta_out: Dict[str, Dict[str, Any]] = dict(existing_meta)

    for code in OVERNIGHT_CODES:
        spec = SYMBOL_BY_CODE[code]
        y = parsed_yahoo.get(code)
        s = sina_map.get(code)
        if y and y.get("ok") and y.get("bars"):
            bars: List[Tuple[int, float]] = y["bars"]
            pre = y.get("pre_close")
            last_px = y.get("last_price") or bars[-1][1]
            last_pct = _pct(last_px, pre)
            sym_date = _bjt_dt(bars[-1][0]).strftime("%Y-%m-%d")
            asof_hm = _bjt_dt(bars[-1][0]).strftime("%H:%M")
            pcts = _resample_session_to_241(
                bars,
                pre,
                y.get("sess_start"),
                y.get("sess_end"),
                int(y.get("lunch_gap_min") or 0),
            )
            entry = {
                "code": code,
                "name": spec["name"],
                "status": "ok",
                "source": str(y.get("source") or "yahoo"),
                "snapshot_only": False,
                "date": sym_date,
                "asof": asof_hm,
                "pre_close": round(pre, 4) if pre else None,
                "last_price": round(last_px, 4) if last_px else None,
                "last_pct": last_pct,
                "stale_reason": "",
                "error": "",
                "pcts": pcts,
            }
            series[code] = entry
            if code not in meta_out:
                meta_out[code] = {k: v for k, v in entry.items() if k != "pcts"}
        elif s and s.get("ok"):
            entry = {
                "code": code,
                "name": spec["name"],
                "status": "stale",
                "source": "sina",
                "snapshot_only": True,
                "date": s.get("date") or "",
                "asof": s.get("asof") or "",
                "pre_close": s.get("pre_close"),
                "last_price": s.get("price"),
                "last_pct": s.get("pct"),
                "stale_reason": "Yahoo不可用，回退新浪快照",
                "error": (y or {}).get("error") or "yahoo_unavailable",
                "pcts": [None] * OVERNIGHT_SLOTS,
            }
            series[code] = entry
            if code not in meta_out:
                meta_out[code] = {k: v for k, v in entry.items() if k != "pcts"}
        else:
            err = (y or {}).get("error") or "fetch_failed"
            entry = {
                "code": code,
                "name": spec["name"],
                "status": "error",
                "source": "none",
                "snapshot_only": False,
                "date": "",
                "asof": "",
                "pre_close": None,
                "last_price": None,
                "last_pct": None,
                "stale_reason": "",
                "error": err,
                "pcts": [None] * OVERNIGHT_SLOTS,
            }
            series[code] = entry
            if code not in meta_out:
                meta_out[code] = {k: v for k, v in entry.items() if k != "pcts"}

    return {
        "slot_count": OVERNIGHT_SLOTS,
        "progress_pct": progress_pct,
        "series": series,
    }, meta_out


def _fetch_one_yahoo(
    spec: Dict[str, Any],
    http_get: Callable[..., Tuple[int, str]],
) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    url = YAHOO_URL_TPL.format(encoded=spec["encoded"], rng=spec["range"])
    try:
        status, body = http_get(
            url, headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_S, use_proxy=True, encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        return code, {"ok": False, "code": code, "error": f"{type(exc).__name__}: {exc}"}
    if int(status or 0) != 200:
        return code, {"ok": False, "code": code, "error": f"http_{status}"}
    return code, parse_yahoo_chart(code, body, spec)


def _fetch_one_tencent_us(
    spec: Dict[str, Any],
    http_get: Callable[..., Tuple[int, str]],
) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    qcode = _GS.TENCENT_US_CODES.get(code)
    if not qcode:
        return code, {"ok": False, "code": code, "error": "tencent_unsupported"}
    url = _GS.TENCENT_US_URL_TPL.format(qcode=qcode)
    try:
        status, body = http_get(
            url, headers={"User-Agent": "Mozilla/5.0"}, timeout=HTTP_TIMEOUT_S, use_proxy=False, encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        return code, {"ok": False, "code": code, "error": f"tencent_{type(exc).__name__}: {exc}"}
    if int(status or 0) != 200:
        return code, {"ok": False, "code": code, "error": f"tencent_http_{status}"}
    return code, _GS.parse_tencent_us_minute(code, body, spec)


def _fetch_sina_all(http_get: Callable[..., Tuple[int, str]]) -> Dict[str, Dict[str, Any]]:
    try:
        status, body = http_get(
            SINA_URL, headers=SINA_HEADERS, timeout=HTTP_TIMEOUT_S, use_proxy=False, encoding="gb18030",
        )
    except Exception:  # noqa: BLE001
        return {}
    if int(status or 0) != 200:
        return {}
    return parse_sina_snapshots(body)


def _fetch_live_doc(
    ctx: Any,
    *,
    http_get: Optional[Callable[..., Tuple[int, str]]],
    ex_fetch: Optional[Callable[..., Dict[str, Dict[str, Any]]]],
    prefer_domestic: Optional[bool],
    now_dt: datetime,
    mono: Callable[[], float],
    eff_ttl: float,
) -> Dict[str, Any]:
    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else (getattr(quotes, "http_get_text", None) if quotes is not None else None)
    ex_getter = ex_fetch if ex_fetch is not None else (getattr(quotes, "global_ex_ticks", None) if quotes is not None else None)

    domestic_mode = bool(prefer_domestic) if prefer_domestic is not None else (ctx is not None or ex_fetch is not None)

    parsed_curves: Dict[str, Dict[str, Any]] = {}
    sina_map: Dict[str, Dict[str, Any]] = {}
    ex_raw: Dict[str, Dict[str, Any]] = {}

    if domestic_mode:
        # 1) 并行启动：eltdx 7727（0.04s 国内直连）、新浪 0 秒实时、Yahoo 亚盘 3 只官方曲线
        asian_specs = [s for s in SYMBOLS if s["code"] in ASIAN_CODES]
        with ThreadPoolExecutor(max_workers=6) as pool:
            f_ex = pool.submit(ex_getter, _GS.ELTDX_FETCH_CODES) if callable(ex_getter) else None
            f_sina = pool.submit(_fetch_sina_all, getter) if callable(getter) else None
            f_asian_y = (
                [pool.submit(_fetch_one_yahoo, spec, getter) for spec in asian_specs]
                if callable(getter) else []
            )

            if f_ex is not None:
                try:
                    ex_raw = f_ex.result(timeout=HTTP_TIMEOUT_S) or {}
                except Exception:  # noqa: BLE001
                    ex_raw = {}
            if f_sina is not None:
                try:
                    sina_map = f_sina.result(timeout=HTTP_TIMEOUT_S + 1.0) or {}
                except Exception:  # noqa: BLE001
                    sina_map = {}
            for fut in f_asian_y:
                try:
                    code, res = fut.result(timeout=HTTP_TIMEOUT_S + 1.5)
                    parsed_curves[code] = res
                except Exception:  # noqa: BLE001
                    pass

        # 2) 美股现货三指数：优先 eltdx 7727 -> 缺失时走腾讯国内直连 -> 再回退 Yahoo
        us_specs = [s for s in SYMBOLS if s["code"] in _GS.ELTDX_US_CODES]
        missing_us: List[Dict[str, Any]] = []
        for spec in us_specs:
            code = spec["code"]
            ex_cd = _GS.ELTDX_US_CODES[code]
            rec = _GS.parse_eltdx_us_record(code, ex_raw.get(ex_cd), spec, now_dt)
            if rec.get("ok"):
                parsed_curves[code] = rec
            else:
                missing_us.append(spec)

        if missing_us and callable(getter):
            still_missing_us: List[Dict[str, Any]] = []
            with ThreadPoolExecutor(max_workers=len(missing_us)) as pool:
                futs = [pool.submit(_fetch_one_tencent_us, spec, getter) for spec in missing_us]
                for fut in futs:
                    try:
                        code, res = fut.result(timeout=HTTP_TIMEOUT_S + 1.0)
                        if res.get("ok"):
                            parsed_curves[code] = res
                        else:
                            still_missing_us.append(SYMBOL_BY_CODE[code])
                    except Exception:  # noqa: BLE001
                        pass
            for spec in missing_us:
                if spec["code"] not in parsed_curves and spec not in still_missing_us:
                    still_missing_us.append(spec)
            if still_missing_us:
                with ThreadPoolExecutor(max_workers=len(still_missing_us)) as pool:
                    futs = [pool.submit(_fetch_one_yahoo, spec, getter) for spec in still_missing_us]
                    for fut in futs:
                        try:
                            code, res = fut.result(timeout=HTTP_TIMEOUT_S + 1.5)
                            parsed_curves[code] = res
                        except Exception:  # noqa: BLE001
                            pass

        # 3) 日韩断代理兜底：若 Yahoo 失败，自动切到 eltdx 7727（NK0Y / C_NQJP / D_NQKR）
        for code in ("^N225", "^KS11"):
            if not (parsed_curves.get(code) or {}).get("ok") and ex_raw:
                fb = _GS.parse_eltdx_asian_fallback(code, ex_raw, SYMBOL_BY_CODE[code], now_dt)
                if fb.get("ok"):
                    parsed_curves[code] = fb

        for spec in SYMBOLS:
            if spec["code"] not in parsed_curves:
                parsed_curves[spec["code"]] = {
                    "ok": False,
                    "code": spec["code"],
                    "error": "http_get_unavailable" if not callable(getter) else "timeout",
                }
    elif callable(getter):
        with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
            futs = [pool.submit(_fetch_one_yahoo, spec, getter) for spec in SYMBOLS]
            for fut in futs:
                try:
                    code, res = fut.result(timeout=HTTP_TIMEOUT_S + 1.5)
                    parsed_curves[code] = res
                except Exception:  # noqa: BLE001
                    pass
        for spec in SYMBOLS:
            if spec["code"] not in parsed_curves:
                parsed_curves[spec["code"]] = {"ok": False, "code": spec["code"], "error": "timeout"}

        need_sina = any(not (parsed_curves.get(s["code"]) or {}).get("ok") for s in SYMBOLS)
        if need_sina:
            sina_map = _fetch_sina_all(getter)
    else:
        for spec in SYMBOLS:
            parsed_curves[spec["code"]] = {"ok": False, "code": spec["code"], "error": "http_get_unavailable"}

    asian_beijing, meta_map = build_asian_beijing(parsed_curves, sina_map, now_dt)
    if domestic_mode and sina_map:
        _GS.stitch_sina_realtime(asian_beijing, meta_map, sina_map, now_dt)
    overnight_norm, meta_map = build_overnight_norm(parsed_curves, sina_map, meta_map)

    any_ok = any(m.get("status") in ("ok", "stale") for m in meta_map.values())
    doc: Dict[str, Any] = {
        "ok": any_ok,
        "asof": now_dt.astimezone(TZ_BJT).strftime("%Y-%m-%d %H:%M:%S"),
        "cache_ttl_s": int(eff_ttl),
        "cached": False,
        "symbols": meta_map,
        "asian_beijing": asian_beijing,
        "overnight_norm": overnight_norm,
    }
    if any_ok:
        with _CACHE_LOCK:
            _CACHE["at"] = float(mono())
            _CACHE["doc"] = doc
        _disk_write(ctx, doc)
    return doc


def _spawn_bg_refresh(
    ctx: Any,
    *,
    http_get: Optional[Callable[..., Tuple[int, str]]],
    ex_fetch: Optional[Callable[..., Dict[str, Dict[str, Any]]]],
    prefer_domestic: Optional[bool],
    mono: Callable[[], float],
    eff_ttl: float,
) -> None:
    with _CACHE_LOCK:
        if _CACHE.get("bg_refreshing"):
            return
        _CACHE["bg_refreshing"] = True

    def _worker() -> None:
        try:
            _fetch_live_doc(
                ctx, http_get=http_get, ex_fetch=ex_fetch,
                prefer_domestic=prefer_domestic, now_dt=datetime.now(TZ_BJT),
                mono=mono, eff_ttl=eff_ttl,
            )
        except Exception:  # noqa: BLE001 - 后台静默刷新失败不抛出
            pass
        finally:
            with _CACHE_LOCK:
                _CACHE["bg_refreshing"] = False

    threading.Thread(target=_worker, name="intraday-global-swr", daemon=True).start()


def fetch_global_indices(
    ctx: Any = None,
    *,
    http_get: Optional[Callable[..., Tuple[int, str]]] = None,
    ex_fetch: Optional[Callable[..., Dict[str, Dict[str, Any]]]] = None,
    prefer_domestic: Optional[bool] = None,
    force: bool = False,
    now: Optional[datetime] = None,
    monotonic_now: Optional[Callable[[], float]] = None,
    allow_swr: Optional[bool] = None,
) -> Dict[str, Any]:
    """并发拉取美日韩 6 只核心外盘指数并输出双序列（含分级 TTL、盘后落盘与 SWR 后台刷新）。

    生产模式（``prefer_domestic=True``，当传入 ``ctx`` 或 ``ex_fetch`` 时默认开启）：
    - 美股现货三指数优先走国内直连主源：**eltdx 7727 独立扩展通道 → 腾讯国内直连分时** → Yahoo 兜底；
    - 纳指期货 ``NQ=F`` 始终并行拉取 **新浪国内直连 0 秒实时 ``hf_NQ``** 缝合尾端，消除 CME 10 分钟延迟；
    - 日韩现货由 Yahoo 补齐官方日内曲线并缝合新浪 ``b_NKY``/``b_KOSPI``，断代理时自动降级到 **eltdx 7727**。
    """
    mono = monotonic_now or time.monotonic
    t_mono = float(mono())
    now_dt = now if isinstance(now, datetime) else datetime.now(TZ_BJT)
    eff_ttl = _effective_ttl(ctx, now_dt)
    swr_on = (
        bool(allow_swr) if allow_swr is not None
        else (ctx is not None and http_get is None and ex_fetch is None)
    )

    if not force:
        with _CACHE_LOCK:
            cached = _CACHE.get("doc")
            cached_at = float(_CACHE.get("at") or 0.0)
        if cached is not None:
            age = max(0.0, t_mono - cached_at)
            if age < eff_ttl:
                return {**cached, "cached": True}
            if swr_on and age < STALE_MAX_S:
                _spawn_bg_refresh(
                    ctx, http_get=http_get, ex_fetch=ex_fetch,
                    prefer_domestic=prefer_domestic, mono=mono, eff_ttl=eff_ttl,
                )
                return {**cached, "cached": True}
        elif swr_on:
            disk = _disk_read(ctx)
            if disk is not None:
                saved_ts, disk_doc = disk
                saved_age = max(0.0, time.time() - saved_ts)
                if saved_age < STALE_MAX_S:
                    with _CACHE_LOCK:
                        _CACHE["doc"] = disk_doc
                        _CACHE["at"] = t_mono - saved_age
                    if saved_age >= eff_ttl:
                        _spawn_bg_refresh(
                            ctx, http_get=http_get, ex_fetch=ex_fetch,
                            prefer_domestic=prefer_domestic, mono=mono, eff_ttl=eff_ttl,
                        )
                    return {**disk_doc, "cached": True}

    return _fetch_live_doc(
        ctx, http_get=http_get, ex_fetch=ex_fetch,
        prefer_domestic=prefer_domestic, now_dt=now_dt,
        mono=mono, eff_ttl=eff_ttl,
    )


# ---------------------------------------------------------------- 历史回放外盘（严格因果 + 双级缓存）

def _norm_d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""


def _norm_hms(raw: Any, default: str = "15:00:00") -> str:
    s = str(raw or "").strip()
    if not s:
        return default
    parts = s.split(":")
    try:
        hh = max(0, min(23, int(parts[0])))
        mm = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
        ss = max(0, min(59, int(parts[2]))) if len(parts) > 2 else 0
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    except ValueError:
        return default


def _replay_disk_read(ctx: Any, d8: str) -> Optional[Dict[str, Any]]:
    reader = getattr(ctx, "cache_read", None) if ctx is not None else None
    if not callable(reader):
        return None
    try:
        raw = reader(REPLAY_DISK_PREFIX + d8)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(raw, dict) or raw.get("v") != 1 or raw.get("date") != _d8_to_iso(d8):
        return None
    return raw


def _replay_disk_write(ctx: Any, d8: str, bundle: Dict[str, Any]) -> None:
    writer = getattr(ctx, "cache_write", None) if ctx is not None else None
    if not callable(writer):
        return
    try:
        writer(REPLAY_DISK_PREFIX + d8, bundle)
    except Exception:  # noqa: BLE001
        pass


def _fetch_one_yahoo_hist(
    spec: Dict[str, Any],
    p1: int,
    p2: int,
    iv: str,
    http_get: Callable[..., Tuple[int, str]],
) -> Dict[str, Any]:
    code = spec["code"]
    url = YAHOO_HIST_URL_TPL.format(encoded=spec["encoded"], p1=int(p1), p2=int(p2), iv=iv)
    try:
        status, body = http_get(
            url, headers=YAHOO_HEADERS, timeout=HTTP_TIMEOUT_S + 2.0, use_proxy=True, encoding="utf-8",
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": code, "error": f"{type(exc).__name__}: {exc}"}
    if int(status or 0) != 200:
        return {"ok": False, "code": code, "error": f"http_{status}", "http_status": int(status or 0)}
    return parse_yahoo_chart(code, body, spec)


def _split_sessions(bars: Sequence[Tuple[int, float]], gap_s: int = 6 * 3600) -> List[List[Tuple[int, float]]]:
    if not bars:
        return []
    sessions: List[List[Tuple[int, float]]] = [[bars[0]]]
    for item in bars[1:]:
        if item[0] - sessions[-1][-1][0] > gap_s:
            sessions.append([item])
        else:
            sessions[-1].append(item)
    return sessions


def _select_replay_session(
    code: str,
    parsed: Dict[str, Any],
    target_iso: str,
    is_us: bool,
) -> Dict[str, Any]:
    """从多日历史 bars 中提取目标回放日严格因果交易段与昨收基线。"""
    bars: List[Tuple[int, float]] = list(parsed.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed.get("error") or "no_bars"}
    target_day = datetime.strptime(target_iso, "%Y-%m-%d").replace(tzinfo=TZ_BJT)
    spec = SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})

    if is_us:
        # 隔夜美股：严格取 target_iso 08:30 BJT 之前已收盘的最近一场美股常规交易
        us_cutoff = int((target_day + timedelta(hours=8, minutes=30)).timestamp())
        causal = [b for b in bars if b[0] <= us_cutoff]
        if not causal:
            return {"ok": False, "code": code, "error": "no_overnight_us_bars"}
        sessions = _split_sessions(causal, gap_s=6 * 3600)
        picked = sessions[-1]
        pre_close = sessions[-2][-1][1] if len(sessions) >= 2 else parsed.get("pre_close")
        if pre_close is None or pre_close <= 0:
            pre_close = picked[0][1]
        return {
            "ok": True,
            "code": code,
            "name": spec["name"],
            "source": str(parsed.get("source") or "yahoo"),
            "degraded_daily": False,
            "pre_close": float(pre_close),
            "bars": [[int(t), float(c)] for t, c in picked],
            "sess_start": int(picked[0][0]),
            "sess_end": int(picked[0][0]) + 390 * 60,
            "lunch_gap_min": 0,
            "sym_date": _bjt_dt(picked[-1][0]).strftime("%Y-%m-%d"),
            "error": "",
        }

    if code == "NQ=F":
        day_bars = [
            b for b in bars
            if _bjt_dt(b[0]).strftime("%Y-%m-%d") == target_iso
            and "08:00" <= _bjt_dt(b[0]).strftime("%H:%M") <= "15:00"
        ]
        if not day_bars:
            return {"ok": False, "code": code, "error": "no_asian_nq_bars"}
        pre_cands = [
            c for ts, c in bars
            if _bjt_dt(ts).strftime("%Y-%m-%d") == target_iso
            and "04:50" <= _bjt_dt(ts).strftime("%H:%M") <= "05:59"
        ]
        if not pre_cands:
            day0_ts = int((target_day + timedelta(hours=6)).timestamp())
            pre_cands = [c for ts, c in bars if ts < day0_ts]
        pre_close = pre_cands[-1] if pre_cands else (parsed.get("pre_close") or day_bars[0][1])
        return {
            "ok": True,
            "code": code,
            "name": spec["name"],
            "source": str(parsed.get("source") or "yahoo"),
            "degraded_daily": False,
            "pre_close": float(pre_close),
            "bars": [[int(t), float(c)] for t, c in day_bars],
            "sess_start": int((target_day + timedelta(hours=8)).timestamp()),
            "sess_end": int((target_day + timedelta(hours=15)).timestamp()),
            "lunch_gap_min": 0,
            "sym_date": target_iso,
            "error": "",
        }

    # 日经225 / 韩国KOSPI：取 target_iso 当日 BJT 分时；昨收取严格 < target_iso 的最后一根 bar
    day_bars = [b for b in bars if _bjt_dt(b[0]).strftime("%Y-%m-%d") == target_iso]
    if not day_bars:
        return {"ok": False, "code": code, "error": f"no_asian_bars_{target_iso}"}
    prev_bars = [b for b in bars if _bjt_dt(b[0]).strftime("%Y-%m-%d") < target_iso]
    pre_close = prev_bars[-1][1] if prev_bars else (parsed.get("pre_close") or day_bars[0][1])
    sess_start = int((target_day + timedelta(hours=8)).timestamp())
    sess_end = int((target_day + timedelta(hours=14, minutes=30)).timestamp())
    return {
        "ok": True,
        "code": code,
        "name": spec["name"],
        "source": str(parsed.get("source") or "yahoo"),
        "degraded_daily": False,
        "pre_close": float(pre_close),
        "bars": [[int(t), float(c)] for t, c in day_bars],
        "sess_start": sess_start,
        "sess_end": sess_end,
        "lunch_gap_min": int(spec.get("lunch_gap_min") or 0),
        "sym_date": target_iso,
        "error": "",
    }


def _select_replay_daily_fallback(
    code: str,
    parsed_1d: Dict[str, Any],
    target_iso: str,
    is_us: bool,
) -> Dict[str, Any]:
    """超过 Yahoo 60 日分钟线保留窗口时，降级为日线收盘涨跌幅（绝不编造分时曲线）。"""
    bars: List[Tuple[int, float]] = list(parsed_1d.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed_1d.get("error") or "no_daily_bars"}
    spec = SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})
    dated = [(_bjt_dt(ts).strftime("%Y-%m-%d"), ts, c) for ts, c in bars]
    if is_us:
        # 隔夜美股：取严格早于 target_iso 的最近一日日线（或前夜美东日）
        cand = [x for x in dated if x[0] < target_iso]
        if not cand:
            return {"ok": False, "code": code, "error": "no_us_daily_bar"}
        picked = cand[-1]
        pre = cand[-2][2] if len(cand) >= 2 else parsed_1d.get("pre_close")
    else:
        exact = [x for x in dated if x[0] == target_iso]
        prev = [x for x in dated if x[0] < target_iso]
        if not exact:
            return {"ok": False, "code": code, "error": f"no_asian_daily_bar_{target_iso}"}
        picked = exact[-1]
        pre = prev[-1][2] if prev else parsed_1d.get("pre_close")
    if pre is None or pre <= 0:
        return {"ok": False, "code": code, "error": "no_daily_pre_close"}
    return {
        "ok": True,
        "code": code,
        "name": spec["name"],
        "source": "yahoo_1d",
        "degraded_daily": True,
        "pre_close": float(pre),
        "bars": [[int(picked[1]), float(picked[2])]],
        "sess_start": None,
        "sess_end": None,
        "lunch_gap_min": 0,
        "sym_date": picked[0],
        "error": "",
    }


def _fetch_replay_symbol(
    spec: Dict[str, Any],
    d8: str,
    http_get: Optional[Callable[..., Tuple[int, str]]],
    ex_kline: Optional[Callable[..., Dict[str, Any]]],
) -> Tuple[str, Dict[str, Any]]:
    code = spec["code"]
    is_us = spec.get("group") == "us"
    iso = _d8_to_iso(d8)
    target_day = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=TZ_BJT)
    p1 = int((target_day - timedelta(days=5)).timestamp())
    p2 = int((target_day + timedelta(days=1, hours=2)).timestamp())

    last_err = "http_get_unavailable"
    # 1) 主源：Yahoo v8 历史 5m（覆盖近 60 日，速度与精度最佳）
    if callable(http_get):
        res_5m = _fetch_one_yahoo_hist(spec, p1, p2, "5m", http_get)
        if res_5m.get("ok"):
            picked = _select_replay_session(code, res_5m, iso, is_us=is_us)
            if picked.get("ok"):
                return code, picked
            last_err = picked.get("error") or "session_not_found"
        else:
            last_err = res_5m.get("error") or "yahoo_5m_failed"

    # 2) 兜底 1：eltdx 7727 global_ex_kline（若可用且覆盖该日）
    if callable(ex_kline):
        for ex_cd in _GS.ELTDX_KLINE_CANDIDATES.get(code, ()):
            try:
                raw_kl = ex_kline(ex_cd, period="5m", count=400)
            except Exception:  # noqa: BLE001
                continue
            parsed_kl = _GS.parse_eltdx_kline_bars(code, raw_kl, spec)
            if parsed_kl.get("ok"):
                picked = _select_replay_session(code, parsed_kl, iso, is_us=is_us)
                if picked.get("ok"):
                    return code, picked

    # 3) 兜底 2：超过分钟保留窗口的早期日期，降级 Yahoo 1d 日线（绝不造假分时曲线）
    if callable(http_get):
        p1_d = int((target_day - timedelta(days=12)).timestamp())
        res_1d = _fetch_one_yahoo_hist(spec, p1_d, p2, "1d", http_get)
        if res_1d.get("ok"):
            fb = _select_replay_daily_fallback(code, res_1d, iso, is_us=is_us)
            if fb.get("ok"):
                return code, fb
            last_err = fb.get("error") or last_err

    return code, {
        "ok": False,
        "code": code,
        "name": spec["name"],
        "source": "none",
        "degraded_daily": False,
        "pre_close": None,
        "bars": [],
        "sess_start": None,
        "sess_end": None,
        "lunch_gap_min": int(spec.get("lunch_gap_min") or 0),
        "sym_date": "",
        "error": last_err,
    }


def _get_replay_bundle(
    d8: str,
    ctx: Any = None,
    *,
    http_get: Optional[Callable[..., Tuple[int, str]]] = None,
    ex_kline: Optional[Callable[..., Dict[str, Any]]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    d8_n = _norm_d8(d8)
    iso = _d8_to_iso(d8_n)
    if not d8_n:
        return {"v": 1, "date": "", "symbols": {}}

    if not force:
        with _REPLAY_LOCK:
            hit = _REPLAY_CACHE.get(d8_n)
            if hit is not None:
                return hit
        if http_get is None and ex_kline is None:
            disk = _replay_disk_read(ctx, d8_n)
            if disk is not None:
                with _REPLAY_LOCK:
                    _REPLAY_CACHE[d8_n] = disk
                return disk

    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else (getattr(quotes, "http_get_text", None) if quotes is not None else None)
    ex_kl = ex_kline if ex_kline is not None else (getattr(quotes, "global_ex_kline", None) if quotes is not None else None)

    sym_map: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=len(SYMBOLS)) as pool:
        futs = [pool.submit(_fetch_replay_symbol, spec, d8_n, getter, ex_kl) for spec in SYMBOLS]
        for fut in futs:
            try:
                code, rec = fut.result(timeout=HTTP_TIMEOUT_S + 4.0)
                sym_map[code] = rec
            except Exception:  # noqa: BLE001
                pass
    for spec in SYMBOLS:
        if spec["code"] not in sym_map:
            sym_map[spec["code"]] = {
                "ok": False, "code": spec["code"], "name": spec["name"],
                "source": "none", "degraded_daily": False, "pre_close": None,
                "bars": [], "sess_start": None, "sess_end": None,
                "lunch_gap_min": int(spec.get("lunch_gap_min") or 0),
                "sym_date": "", "error": "timeout",
            }

    bundle: Dict[str, Any] = {"v": 1, "date": iso, "symbols": sym_map}
    if any(r.get("ok") for r in sym_map.values()):
        with _REPLAY_LOCK:
            if len(_REPLAY_CACHE) >= REPLAY_CACHE_MAX_DAYS:
                _REPLAY_CACHE.pop(next(iter(_REPLAY_CACHE)), None)
            _REPLAY_CACHE[d8_n] = bundle
        if http_get is None and ex_kline is None:
            _replay_disk_write(ctx, d8_n, bundle)
    return bundle


def preload_replay_global_indices(
    d8: str,
    ctx: Any = None,
    *,
    http_get: Optional[Callable[..., Tuple[int, str]]] = None,
    ex_kline: Optional[Callable[..., Dict[str, Any]]] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """预热并缓存指定回放日的历史外盘全天原始序列（供 replay_preload 并行调用）。"""
    d8_n = _norm_d8(d8)
    if not d8_n:
        return {"ok": False, "date": "", "symbols_ok": 0}
    with _REPLAY_LOCK:
        was_cached = (not force) and (d8_n in _REPLAY_CACHE)
    bundle = _get_replay_bundle(d8_n, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force)
    syms = bundle.get("symbols") or {}
    ok_cnt = sum(1 for r in syms.values() if isinstance(r, dict) and r.get("ok"))
    return {"ok": ok_cnt > 0, "date": d8_n, "cached": was_cached, "symbols_ok": ok_cnt}


def slice_replay_global_indices(
    bundle: Dict[str, Any],
    as_of_date: str,
    as_of_time: str = "15:00:00",
) -> Dict[str, Any]:
    """按回放时钟 (as_of_date, as_of_time) 对全天外盘缓存做 O(1) 严格因果截断。"""
    d8 = _norm_d8(as_of_date) or _norm_d8(bundle.get("date"))
    iso = _d8_to_iso(d8)
    hms = _norm_hms(as_of_time, "15:00:00")
    cutoff_dt = datetime.strptime(f"{iso} {hms}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ_BJT)
    cutoff_ts = int(cutoff_dt.timestamp())

    syms_raw = bundle.get("symbols") or {}
    asian_series: Dict[str, Dict[str, Any]] = {}
    overnight_series: Dict[str, Dict[str, Any]] = {}
    meta_map: Dict[str, Dict[str, Any]] = {}

    # 1) 亚盘同轴（^N225 / ^KS11 / NQ=F）：严格截断 ts <= cutoff_ts
    for code in ASIAN_CODES:
        spec = SYMBOL_BY_CODE[code]
        rec = syms_raw.get(code) or {}
        if rec.get("ok") and rec.get("degraded_daily"):
            pre = _pos_num(rec.get("pre_close"))
            raw_bars = rec.get("bars") or []
            px = _pos_num(raw_bars[-1][1]) if raw_bars else None
            # 早期日线降级：盘中未收盘时不泄露当日收盘涨跌幅，14:30 后展示日线收盘
            if hms < "14:30:00":
                entry = {
                    "code": code, "name": spec["name"], "status": "stale",
                    "source": str(rec.get("source") or "yahoo_1d"),
                    "snapshot_only": True, "date": rec.get("sym_date") or iso,
                    "asof": hms[:5], "pre_close": round(pre, 4) if pre else None,
                    "last_price": None, "last_pct": None,
                    "stale_reason": "早期日期超出分钟线保留窗口（收盘后可见日线）",
                    "error": "", "points": [],
                }
            else:
                entry = {
                    "code": code, "name": spec["name"], "status": "stale",
                    "source": str(rec.get("source") or "yahoo_1d"),
                    "snapshot_only": True, "date": rec.get("sym_date") or iso,
                    "asof": "15:00", "pre_close": round(pre, 4) if pre else None,
                    "last_price": round(px, 4) if px else None,
                    "last_pct": _pct(px, pre),
                    "stale_reason": "早期日期超出分钟线保留窗口，展示日线收盘涨跌幅",
                    "error": "", "points": [],
                }
            asian_series[code] = entry
            meta_map[code] = {k: v for k, v in entry.items() if k != "points"}
        elif rec.get("ok") and rec.get("bars"):
            pre = _pos_num(rec.get("pre_close"))
            bars_cut = [(int(t), float(c)) for t, c in rec["bars"] if int(t) <= cutoff_ts]
            points: List[Dict[str, Any]] = []
            by_hm: Dict[str, float] = {}
            for ts, c in bars_cut:
                hm = _bjt_dt(ts).strftime("%H:%M")
                if "08:00" <= hm <= "15:00":
                    by_hm[hm] = c
            for hm in sorted(by_hm):
                pv = _pct(by_hm[hm], pre)
                if pv is not None:
                    points.append({"t": hm, "pct": pv})
            if bars_cut:
                last_px = bars_cut[-1][1]
                last_pct = _pct(last_px, pre)
                asof_hm = _bjt_dt(bars_cut[-1][0]).strftime("%H:%M")
                status = "ok"
                stale_reason = ""
            else:
                last_px = None
                last_pct = None
                asof_hm = hms[:5]
                status = "stale"
                stale_reason = "尚未开盘"
            entry = {
                "code": code, "name": spec["name"], "status": status,
                "source": str(rec.get("source") or "yahoo"),
                "snapshot_only": False, "date": rec.get("sym_date") or iso,
                "asof": asof_hm, "pre_close": round(pre, 4) if pre else None,
                "last_price": round(last_px, 4) if last_px else None,
                "last_pct": last_pct, "stale_reason": stale_reason,
                "error": "", "points": points,
            }
            asian_series[code] = entry
            meta_map[code] = {k: v for k, v in entry.items() if k != "points"}
        else:
            entry = {
                "code": code, "name": spec["name"], "status": "error",
                "source": "none", "snapshot_only": False, "date": "", "asof": "",
                "pre_close": None, "last_price": None, "last_pct": None,
                "stale_reason": "", "error": rec.get("error") or "fetch_failed",
                "points": [],
            }
            asian_series[code] = entry
            meta_map[code] = {k: v for k, v in entry.items() if k != "points"}

    # 2) 归一化序列（^IXIC / ^GSPC / ^DJI 取前夜已收盘走势；^N225 / ^KS11 严格截断 <= cutoff_ts）
    progress_pct = [round(i * 100.0 / float(OVERNIGHT_SLOTS - 1), 2) for i in range(OVERNIGHT_SLOTS)]
    for code in OVERNIGHT_CODES:
        spec = SYMBOL_BY_CODE[code]
        rec = syms_raw.get(code) or {}
        is_us = spec.get("group") == "us"
        if rec.get("ok") and rec.get("degraded_daily"):
            pre = _pos_num(rec.get("pre_close"))
            raw_bars = rec.get("bars") or []
            px = _pos_num(raw_bars[-1][1]) if raw_bars else None
            hide_asian = (not is_us) and hms < "14:30:00"
            entry = {
                "code": code, "name": spec["name"], "status": "stale",
                "source": str(rec.get("source") or "yahoo_1d"),
                "snapshot_only": True, "date": rec.get("sym_date") or iso,
                "asof": hms[:5] if hide_asian else "收盘",
                "pre_close": round(pre, 4) if pre else None,
                "last_price": None if hide_asian else (round(px, 4) if px else None),
                "last_pct": None if hide_asian else _pct(px, pre),
                "stale_reason": (
                    "早期日期超出分钟线保留窗口（收盘后可见日线）" if hide_asian
                    else "早期日期超出分钟线保留窗口，展示日线收盘涨跌幅"
                ),
                "error": "", "pcts": [None] * OVERNIGHT_SLOTS,
            }
            overnight_series[code] = entry
            if code not in meta_map:
                meta_map[code] = {k: v for k, v in entry.items() if k != "pcts"}
        elif rec.get("ok") and rec.get("bars"):
            pre = _pos_num(rec.get("pre_close"))
            raw_bars = [(int(t), float(c)) for t, c in rec["bars"]]
            bars_use = raw_bars if is_us else [b for b in raw_bars if b[0] <= cutoff_ts]
            if bars_use:
                last_px = bars_use[-1][1]
                last_pct = _pct(last_px, pre)
                asof_hm = _bjt_dt(bars_use[-1][0]).strftime("%H:%M")
                pcts = _resample_session_to_241(
                    bars_use, pre, rec.get("sess_start"), rec.get("sess_end"),
                    int(rec.get("lunch_gap_min") or 0),
                )
                status = "ok"
                stale_reason = ""
            else:
                last_px = None
                last_pct = None
                asof_hm = hms[:5]
                pcts = [None] * OVERNIGHT_SLOTS
                status = "stale"
                stale_reason = "尚未开盘"
            entry = {
                "code": code, "name": spec["name"], "status": status,
                "source": str(rec.get("source") or "yahoo"),
                "snapshot_only": False, "date": rec.get("sym_date") or iso,
                "asof": asof_hm, "pre_close": round(pre, 4) if pre else None,
                "last_price": round(last_px, 4) if last_px else None,
                "last_pct": last_pct, "stale_reason": stale_reason,
                "error": "", "pcts": pcts,
            }
            overnight_series[code] = entry
            if code not in meta_map:
                meta_map[code] = {k: v for k, v in entry.items() if k != "pcts"}
        else:
            entry = {
                "code": code, "name": spec["name"], "status": "error",
                "source": "none", "snapshot_only": False, "date": "", "asof": "",
                "pre_close": None, "last_price": None, "last_pct": None,
                "stale_reason": "", "error": rec.get("error") or "fetch_failed",
                "pcts": [None] * OVERNIGHT_SLOTS,
            }
            overnight_series[code] = entry
            if code not in meta_map:
                meta_map[code] = {k: v for k, v in entry.items() if k != "pcts"}

    any_ok = any(m.get("status") in ("ok", "stale") for m in meta_map.values())
    return {
        "ok": any_ok,
        "replay": True,
        "replay_date": iso,
        "asof": f"{iso} {hms}",
        "cache_ttl_s": 0,
        "cached": True,
        "symbols": meta_map,
        "asian_beijing": {
            "start": "08:00",
            "end": "15:00",
            "a_share_start": "09:30",
            "a_share_end": "15:00",
            "lunch_start": "11:30",
            "lunch_end": "13:00",
            "date": iso,
            "slots": _asian_slots(),
            "series": asian_series,
        },
        "overnight_norm": {
            "slot_count": OVERNIGHT_SLOTS,
            "progress_pct": progress_pct,
            "series": overnight_series,
        },
    }


def fetch_replay_global_indices(
    ctx: Any,
    as_of_date: str,
    as_of_time: str = "15:00:00",
    *,
    force: bool = False,
    http_get: Optional[Callable[..., Tuple[int, str]]] = None,
    ex_kline: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """回放态外盘历史分时入口：按回放日读/拉缓存 + 严格因果切片。"""
    d8 = _norm_d8(as_of_date)
    if not d8:
        return {"ok": False, "replay": True, "error": "invalid_replay_date", "symbols": {}}
    bundle = _get_replay_bundle(d8, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force)
    return slice_replay_global_indices(bundle, d8, as_of_time)
