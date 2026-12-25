# -*- coding: utf-8 -*-
"""tools/agent_arena/blind_mask.py · 防背题盲测罩（仅确定性匿名日期/股票/板块代号，保持真实股价与初始资金不变）。"""
from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import re
from typing import Any

from tools.agent_arena.panel_client import normalize_ts_code

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$")
_DT_TEXT_RE = re.compile(r"(?<!\d)(20\d{2})[-/](\d{2})[-/](\d{2})(?:\s+(\d{2}:\d{2}(?::\d{2})?))?(?!\d)")
_DATE8_TEXT_RE = re.compile(r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")
_CN_YMD_TEXT_RE = re.compile(r"(?<!\d)(20\d{2})\s*年\s*(1[0-2]|0?[1-9])\s*月\s*([12]\d|3[01]|0?[1-9])\s*[日号]")
_CN_MD_TEXT_RE = re.compile(r"(?<!\d)(1[0-2]|0?[1-9])\s*月\s*([12]\d|3[01]|0?[1-9])\s*[日号]")
_TS_CODE_TEXT_RE = re.compile(r"\b(\d{6}\.(?:SH|SZ|BJ))\b", re.IGNORECASE)
_CODE6_TEXT_RE = re.compile(r"(?<![\d.])([036]\d{5})(?!\d|\.\d)")
_STK_ALIAS_RE = re.compile(r"^STK-([A-Z]+)$", re.IGNORECASE)
_SEC_ALIAS_RE = re.compile(r"^SEC-([A-Z]+)$", re.IGNORECASE)

_DATE_KEYS: frozenset[str] = frozenset({
    "date", "trade_date", "as_of_date", "as_of_date_iso", "start_date",
    "start_date_iso", "trade_date_iso", "last_bar_date", "rq", "asof",
    "time_label", "opened_at", "valid_until", "ipo_date", "holder_report",
    "state_date", "prev_date", "last_switch",
})
_WALLCLOCK_KEYS: frozenset[str] = frozenset({
    "created_at", "updated_at", "started_at", "ended_at", "fetched_at", "ts",
})
_CODE_KEYS: frozenset[str] = frozenset({
    "ts_code", "code", "chosen_ts_code", "stock_code", "code6",
})
_STOCK_NAME_KEYS: frozenset[str] = frozenset({
    "name", "stock_name", "name_cn", "short_name",
})
_SECTOR_NAME_KEYS: frozenset[str] = frozenset({
    "sector", "sector_name", "sec_name", "board_name", "l1", "l2", "macro_theme_name",
})
_SAFE_PASSTHROUGH_KEYS: frozenset[str] = frozenset({
    "uid", "session_id", "replay_uid", "stopped_uid", "cond_id", "ticket_id", "req_id", "wake_id",
    "mode", "status", "phase", "error", "error_code", "match_code", "tool", "action", "side", "order_type",
    "data_tier", "window_tier", "order", "source", "src", "style_profile",
    "freshness_reason", "agent_id", "sim_uid", "preset_id", "exec_id",
})


def _alpha_index(idx: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA ..."""
    n = int(idx)
    chars: list[str] = []
    while True:
        chars.append(chr(ord("A") + (n % 26)))
        n = n // 26 - 1
        if n < 0:
            break
    return "".join(reversed(chars))


def _norm_d8(raw: Any) -> str:
    m = _DATE8_RE.match(str(raw or "").strip())
    return "".join(m.groups()) if m else ""


def _deterministic_scale(seed: str) -> float:
    _ = seed
    return 1.0


deterministic_scale = _deterministic_scale


def create_blind_spec(
    replay_uid: str,
    start_date: str,
    *,
    price_scale: float | None = None,
    semi_blind: bool = False,
) -> dict[str, Any]:
    _ = price_scale
    d8 = _norm_d8(start_date) or str(start_date or "").strip()
    return {
        "enabled": True,
        "semi_blind": bool(semi_blind),
        "replay_uid": str(replay_uid),
        "start_date": d8,
        "price_scale": 1.0,
        "code_base_price": {},
        "code_to_alias": {},
        "alias_to_code": {},
        "name_to_alias": {},
        "code_to_name": {},
        "sector_to_alias": {},
        "alias_to_sector": {},
        "sector_name_to_alias": {},
        "date_to_alias": {d8: "Day-001"} if d8 else {},
        "day_counter": 1,
    }


def normalize_semi_blind_price(spec: dict[str, Any] | None, ts_code: str, val: Any, *, base_price: float | None = None) -> Any:
    """半盲模式基准日 100.00 归一化：抹去绝对股价防背题，同时 100% 保留涨跌幅与形态结构。"""
    if not isinstance(spec, dict) or not spec.get("semi_blind") or val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return val
    code = normalize_ts_code(ts_code) or str(ts_code or "")
    bp_map = spec.setdefault("code_base_price", {})
    locked_map = spec.setdefault("code_bp_locked", {})
    bp = bp_map.get(code)
    if base_price and float(base_price) > 0 and (not bp or float(bp) <= 0 or not locked_map.get(code)):
        bp = float(base_price)
        bp_map[code] = bp
        locked_map[code] = True
    elif (not bp or float(bp) <= 0) and float(val) > 0:
        bp = float(val)
        bp_map[code] = bp
    if not bp or float(bp) <= 0:
        return val
    return round(float(val) / float(bp) * 100.0, 2)


def format_anonymous_echelon_tag(spec: dict[str, Any], sector_obj: dict[str, Any], sector_alias: str) -> str:
    """半盲模式匿名板块身位拓扑标签（如 [主线题材SEC-A·热度#1·3连板]），保留板块拓扑且不泄真名。"""
    rk = sector_obj.get("rank")
    grade = str(sector_obj.get("grade") or "").strip()
    ht = sector_obj.get("height") or sector_obj.get("max_lb") or sector_obj.get("lb_height")
    parts = [f"主线题材{sector_alias}"]
    if rk not in (None, ""):
        parts.append(f"热度#{rk}")
    elif grade:
        parts.append(f"级别{grade}")
    if ht not in (None, "") and int(ht) >= 2:
        parts.append(f"{int(ht)}连板")
    return "[" + "·".join(parts) + "]"


def register_code(spec: dict[str, Any], raw_code: str, name: str = "") -> str:
    ts = normalize_ts_code(raw_code)
    if not ts:
        return str(raw_code or "")
    c2a = spec.setdefault("code_to_alias", {})
    a2c = spec.setdefault("alias_to_code", {})
    alias = c2a.get(ts)
    if not alias:
        alias = f"STK-{_alpha_index(len(c2a))}"
        c2a[ts] = alias
        a2c[alias] = ts
    clean_name = str(name or "").strip()
    if clean_name and clean_name != ts and not _STK_ALIAS_RE.match(clean_name):
        spec.setdefault("name_to_alias", {})[clean_name] = alias
        spec.setdefault("code_to_name", {})[ts] = clean_name
    return alias


def register_sector(spec: dict[str, Any], raw_sector: str, name: str = "") -> str:
    sec = str(raw_sector or "").strip()
    if not sec:
        return ""
    s2a = spec.setdefault("sector_to_alias", {})
    a2s = spec.setdefault("alias_to_sector", {})
    alias = s2a.get(sec)
    if not alias:
        alias = f"SEC-{_alpha_index(len(s2a))}"
        s2a[sec] = alias
        a2s[alias] = sec
    clean_name = str(name or "").strip()
    if clean_name and clean_name != sec and not _SEC_ALIAS_RE.match(clean_name):
        spec.setdefault("sector_name_to_alias", {})[clean_name] = alias
    return alias


def register_sector_name(spec: dict[str, Any], raw_name: str) -> str:
    clean = str(raw_name or "").strip()
    if not clean or _SEC_ALIAS_RE.match(clean) or clean.startswith("SEC-"):
        return clean
    sn2a = spec.setdefault("sector_name_to_alias", {})
    if clean in sn2a:
        return str(sn2a[clean])
    alias = f"SEC-N{_alpha_index(len(sn2a))}"
    sn2a[clean] = alias
    return alias


def register_holder_name(spec: dict[str, Any], raw_who: str) -> str:
    clean = str(raw_who or "").strip()
    if not clean or clean.startswith("HOLDER-"):
        return clean
    w2a = spec.setdefault("who_to_alias", {})
    if clean in w2a:
        return str(w2a[clean])
    alias = f"HOLDER-{_alpha_index(len(w2a))}"
    w2a[clean] = alias
    return alias


def _mask_wallclock(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m = _DT_TEXT_RE.search(s)
    if m and m.group(4):
        return f"SYS {m.group(4)}"
    if _DATE8_RE.match(s) or _DATE8_TEXT_RE.search(s):
        return "SYS"
    return s


def _mask_evidence_audit(spec: dict[str, Any], audit: Any) -> Any:
    if not isinstance(audit, dict):
        return _mask_any(spec, audit)
    out: dict[str, Any] = {}
    for k, v in audit.items():
        if k == "tool_call_trace" and isinstance(v, list):
            rows: list[Any] = []
            for item in v:
                if isinstance(item, dict):
                    row = _mask_dict(spec, item, cur_day=None, is_sector_ctx=False)
                    if "ts" in item:
                        row["ts"] = _mask_wallclock(item.get("ts"))
                    rows.append(row)
                else:
                    rows.append(_mask_any(spec, item))
            out[k] = rows
        else:
            out[k] = _mask_any(spec, v)
    return out


def resolve_input_code(spec: dict[str, Any] | None, raw_code: str) -> str:
    s = str(raw_code or "").strip()
    if not s:
        return ""
    if isinstance(spec, dict) and spec.get("enabled"):
        su = s.upper()
        a2c = spec.get("alias_to_code") or {}
        if su in a2c:
            return str(a2c[su])
        # 支持 "盲测股-A" 或 "STK-A" 变体
        if m := _STK_ALIAS_RE.match(su):
            key = f"STK-{m.group(1)}"
            if key in a2c:
                return str(a2c[key])
    return normalize_ts_code(s)


def resolve_input_sector(spec: dict[str, Any] | None, raw_sector: str | None) -> str | None:
    if not raw_sector:
        return None
    s = str(raw_sector).strip()
    if isinstance(spec, dict) and spec.get("enabled"):
        a2s = spec.get("alias_to_sector") or {}
        if s.upper() in a2s:
            return str(a2s[s.upper()])
    return s


def register_date(
    spec: dict[str, Any], raw_date: Any, *, day_index: int | None = None, explicit_bind: bool = False,
) -> str:
    s = str(raw_date or "").strip()
    if not s:
        return ""
    # 带时间部分：YYYY-MM-DD HH:MM:SS 或 YYYYMMDD HH:MM
    time_part = ""
    date_part = s
    if " " in s:
        parts = s.split(" ", 1)
        if _norm_d8(parts[0]):
            date_part, time_part = parts[0], parts[1].strip()
    d8 = _norm_d8(date_part)
    if not d8:
        return s
    d2a = spec.setdefault("date_to_alias", {})
    if d8 in d2a and not explicit_bind:
        alias = d2a[d8]
    elif day_index is not None and int(day_index) >= 1:
        alias = f"Day-{int(day_index):03d}"
        d2a[d8] = alias
        spec["day_counter"] = max(int(spec.get("day_counter") or 1), int(day_index))
    else:
        start_d8 = _norm_d8(spec.get("start_date"))
        if start_d8 and d8 < start_d8:
            try:
                delta = (_dt.datetime.strptime(start_d8, "%Y%m%d").date() - _dt.datetime.strptime(d8, "%Y%m%d").date()).days
                alias = f"Pre-{max(1, delta):03d}"
            except ValueError:
                alias = "Pre-001"
        else:
            nxt = int(spec.get("day_counter") or 1) + 1
            spec["day_counter"] = nxt
            alias = f"Day-{nxt:03d}"
        d2a[d8] = alias
    return f"{alias} {time_part}".strip() if time_part else alias


def scale_price(spec: dict[str, Any] | None, val: Any, *, decimals: int = 3) -> Any:
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return val
    scale = float((spec or {}).get("price_scale") or 1.0)
    return round(float(val) * scale, decimals)


def unscale_price(spec: dict[str, Any] | None, val: Any, *, decimals: int = 2) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return None
    scale = float((spec or {}).get("price_scale") or 1.0)
    if scale <= 0:
        return round(fv, decimals)
    return round(fv / scale, decimals)


def _resolve_cn_month_day(spec: dict[str, Any], month_s: str, day_s: str) -> str:
    m_i, d_i = int(month_s), int(day_s)
    start_d8 = _norm_d8(spec.get("start_date"))
    if len(start_d8) == 8:
        for d8_cand in sorted((spec.get("date_to_alias") or {}).keys()):
            if len(d8_cand) == 8 and int(d8_cand[4:6]) == m_i and int(d8_cand[6:8]) == d_i:
                return register_date(spec, d8_cand)
        yr = int(start_d8[:4])
        sm = int(start_d8[4:6])
        if sm == 12 and m_i == 1:
            yr += 1
        elif sm == 1 and m_i == 12:
            yr -= 1
        try:
            _dt.date(yr, m_i, d_i)
            return register_date(spec, f"{yr:04d}{m_i:02d}{d_i:02d}")
        except ValueError:
            pass
    return f"M{m_i:02d}D{d_i:02d}"


def _mask_epoch_ts(spec: dict[str, Any], val: int | float) -> int | float:
    fv = float(val)
    if fv < 1_000_000_000:
        return val
    start_d8 = _norm_d8(spec.get("start_date")) or "20260101"
    try:
        base_dt = _dt.datetime.strptime(start_d8, "%Y%m%d").replace(tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
        base_ts = int(base_dt.timestamp())
    except ValueError:
        base_ts = 1_700_000_000
    rel = int(round(fv)) - base_ts + 86400
    return rel if isinstance(val, int) else float(rel)


def _scrub_text(spec: dict[str, Any], text: str) -> str:
    out = str(text or "")
    if not out:
        return out
    for real_name, alias in (spec.get("name_to_alias") or {}).items():
        if real_name and real_name in out:
            out = out.replace(real_name, alias)
    for sec_name, alias in (spec.get("sector_name_to_alias") or {}).items():
        if sec_name and sec_name in out:
            out = out.replace(sec_name, alias)
    out = _TS_CODE_TEXT_RE.sub(lambda m: register_code(spec, m.group(1)), out)
    out = _DT_TEXT_RE.sub(
        lambda m: register_date(spec, f"{m.group(1)}{m.group(2)}{m.group(3)}") + (f" {m.group(4)}" if m.group(4) else ""),
        out,
    )
    out = _DATE8_TEXT_RE.sub(lambda m: register_date(spec, f"{m.group(1)}{m.group(2)}{m.group(3)}"), out)
    out = _CN_YMD_TEXT_RE.sub(lambda m: register_date(spec, f"{int(m.group(1)):04d}{int(m.group(2)):02d}{int(m.group(3)):02d}"), out)
    out = _CN_MD_TEXT_RE.sub(lambda m: _resolve_cn_month_day(spec, m.group(1), m.group(2)), out)
    out = _CODE6_TEXT_RE.sub(lambda m: register_code(spec, m.group(1)), out)
    return out


def _mask_dict(spec: dict[str, Any], obj: dict[str, Any], *, cur_day: int | None, is_sector_ctx: bool) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # 预先登记当前对象上的 code+name 对（以及新闻行并行 codes/names 数组）
    raw_code = obj.get("ts_code") or obj.get("code") or obj.get("stock_code") or obj.get("chosen_ts_code") or obj.get("code6")
    raw_name = str(obj.get("name") or obj.get("stock_name") or obj.get("name_cn") or obj.get("short_name") or "").strip()
    is_sector_item = is_sector_ctx or ("mainline_score" in obj) or ("echelon_health" in obj) or (str(raw_code or "").endswith(".TI"))
    is_f10_obj = ("eps_forecast" in obj) or ("pe_ttm" in obj) or ("float_mcap" in obj) or ("holder_report" in obj)
    code_alias = ""
    if is_sector_item:
        if raw_code and isinstance(raw_code, str):
            code_alias = register_sector(spec, raw_code, raw_name)
        elif raw_name:
            code_alias = register_sector_name(spec, raw_name)
    elif raw_code and isinstance(raw_code, str) and normalize_ts_code(raw_code):
        code_alias = register_code(spec, raw_code, raw_name)
    if isinstance(obj.get("codes"), list):
        raw_names_arr = obj.get("names") if isinstance(obj.get("names"), list) else []
        for idx, c_item in enumerate(obj["codes"]):
            nm_item = str(raw_names_arr[idx]) if idx < len(raw_names_arr) else ""
            if normalize_ts_code(str(c_item or "")):
                register_code(spec, str(c_item), nm_item)

    for k, v in obj.items():
        if k == "blind_spec" or k == "blind_reveal_map":
            out[k] = copy.deepcopy(v)
            continue
        if k == "evidence_audit":
            out[k] = _mask_evidence_audit(spec, v)
            continue
        if k in ("watchlist_codes", "ts_codes", "codes", "unlocked_codes") and isinstance(v, list):
            out[k] = [register_code(spec, str(c)) if normalize_ts_code(str(c)) else _scrub_text(spec, str(c)) for c in v]
            continue
        if k == "names" and isinstance(v, list):
            out[k] = [_scrub_text(spec, str(x)) for x in v]
            continue
        if is_f10_obj and k == "asof" and isinstance(v, str):
            out[k] = _mask_wallclock(v)
            continue
        if k == "years" and isinstance(v, list):
            out[k] = [f"Y{i + 1}" for i in range(len(v))]
            continue
        if k in ("mainline_top", "rank_top", "intraday_pct_top", "top_sectors", "sectors"):
            out[k] = _mask_any(spec, v, cur_day=cur_day, is_sector_ctx=True)
            continue
        if k in ("leaders", "core_mids"):
            out[k] = _mask_any(spec, v, cur_day=cur_day, is_sector_ctx=False)
            continue
        if k in _CODE_KEYS and isinstance(v, str) and v.strip():
            if is_sector_item:
                out[k] = register_sector(spec, v, raw_name)
            elif normalize_ts_code(v):
                out[k] = register_code(spec, v, raw_name)
            else:
                out[k] = _scrub_text(spec, v)
            continue
        if k in _STOCK_NAME_KEYS and isinstance(v, str):
            out[k] = code_alias or _scrub_text(spec, v)
            continue
        if k in _SECTOR_NAME_KEYS and isinstance(v, str):
            out[k] = register_sector_name(spec, v) if v.strip() else v
            continue
        if k == "who" and isinstance(v, str):
            out[k] = register_holder_name(spec, v)
            continue
        if k in _WALLCLOCK_KEYS and isinstance(v, str):
            out[k] = _mask_wallclock(v)
            continue
        if k in ("source_ts", "trigger_ts") and isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = _mask_epoch_ts(spec, v)
            continue
        if k == "uid" and isinstance(v, str):
            if v.startswith(("tm_", "arena_", "live_", "dojo_")):
                out[k] = v
            elif ":" in v or _DATE8_TEXT_RE.search(v):
                out[k] = f"nws_{hashlib.sha1(v.encode('utf-8')).hexdigest()[:10]}"
            else:
                out[k] = v
            continue
        if k == "postmortem_markdown" and isinstance(v, str):
            out[k] = _scrub_text(spec, v)
            continue
        if k in _DATE_KEYS and isinstance(v, str):
            is_sess_obj = ("sim_time" in obj) or ("campaign_days" in obj) or ("phase_label" in obj)
            d_idx = cur_day if (is_sess_obj and k in ("as_of_date", "as_of_date_iso", "trade_date", "trade_date_iso")) else None
            out[k] = register_date(spec, v, day_index=d_idx)
            continue
        if isinstance(v, str):
            out[k] = v if k in _SAFE_PASSTHROUGH_KEYS else _scrub_text(spec, v)
            continue
        out[k] = _mask_any(spec, v, cur_day=cur_day, is_sector_ctx=is_sector_ctx)
    if is_sector_item and spec.get("semi_blind") and code_alias:
        out["echelon_tag"] = format_anonymous_echelon_tag(spec, obj, code_alias)
    if spec.get("semi_blind") and raw_code and not is_sector_item and normalize_ts_code(str(raw_code)):
        real_c = normalize_ts_code(str(raw_code))
        bp_seed = obj.get("prev_close") or obj.get("pre_close") or obj.get("open") or obj.get("close") or obj.get("last") or obj.get("last_price")
        if not bp_seed and isinstance(obj.get("prev_5d_bars"), list):
            bp_seed = next((b.get("close") or b.get("open") for b in reversed(obj["prev_5d_bars"]) if isinstance(b, dict) and (b.get("close") or b.get("open"))), None)
        bp_num = float(bp_seed) if bp_seed else None
        for pk in ("open", "high", "low", "close", "last", "prev_close", "pre_close", "limit_up", "limit_down", "last_price", "avg_cost", "stop_loss_1r", "bid1", "ask1", "support_5d", "resistance_5d", "ma5"):
            if pk in out and isinstance(out[pk], (int, float)) and not isinstance(out[pk], bool):
                out[pk] = normalize_semi_blind_price(spec, real_c, out[pk], base_price=bp_num)
        for bar_row in (out.get("prev_5d_bars") if isinstance(out.get("prev_5d_bars"), list) else []):
            if isinstance(bar_row, dict):
                for bpk in ("open", "high", "low", "close"):
                    if bpk in bar_row and isinstance(bar_row[bpk], (int, float)) and not isinstance(bar_row[bpk], bool):
                        bar_row[bpk] = normalize_semi_blind_price(spec, real_c, bar_row[bpk], base_price=bp_num)
    return out


def _mask_any(spec: dict[str, Any], obj: Any, *, cur_day: int | None = None, is_sector_ctx: bool = False) -> Any:
    if isinstance(obj, dict):
        return _mask_dict(spec, obj, cur_day=cur_day, is_sector_ctx=is_sector_ctx)
    if isinstance(obj, list):
        return [_mask_any(spec, x, cur_day=cur_day, is_sector_ctx=is_sector_ctx) for x in obj]
    if isinstance(obj, str):
        return _scrub_text(spec, obj)
    return obj


def mask_payload(spec: dict[str, Any] | None, obj: Any, *, current_day_index: int | None = None) -> Any:
    """对网关返回载荷施加确定性盲测掩码（匿名日期/代码 + 价格资金同比例缩放）。"""
    if not isinstance(spec, dict) or not spec.get("enabled"):
        return obj
    return _mask_any(spec, copy.deepcopy(obj), cur_day=current_day_index, is_sector_ctx=False)


def build_reveal_map(spec: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(spec, dict):
        return {}
    c2n = spec.get("code_to_name") or {}
    stocks = [
        {"alias": alias, "ts_code": code, "name": c2n.get(code, "")}
        for code, alias in (spec.get("code_to_alias") or {}).items()
    ]
    sectors = [
        {"alias": alias, "sector_code": sc}
        for sc, alias in (spec.get("sector_to_alias") or {}).items()
    ]
    dates = [
        {"alias": alias, "trade_date": d8}
        for d8, alias in sorted((spec.get("date_to_alias") or {}).items())
    ]
    return {
        "price_scale": spec.get("price_scale"),
        "start_date": spec.get("start_date"),
        "stocks": stocks,
        "sectors": sectors,
        "dates": dates,
    }
