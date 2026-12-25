# -*- coding: utf-8 -*-
"""app/plugins/sim/_helpers.py · sim 插件共享纯工具原语（时间/代码/只读IO/DB/账本状态辅助）。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import gzip
import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from app.shared.ashare_matching import TZ_SH, normalize_ts_code, round_price

DEFAULT_INITIAL_CASH: float = 500000.0
_DEFAULT_JUMP_TARGETS: frozenset[str] = frozenset(
    {"09:20", "09:25", "09:30", "10:00", "10:30", "11:30", "13:00", "14:30", "15:00"}
)

def now_str(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() if ts is None else ts))

def today8(ts: float | None = None) -> str:
    return time.strftime("%Y%m%d", time.localtime(time.time() if ts is None else ts))

def norm_date8(value: Any) -> str:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""

def date8_to_iso(date8: str) -> str:
    d = norm_date8(date8)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else ""

def parse_hhmm(val: Any) -> int:
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        return iv if iv <= 2400 else int(str(iv)[:4])
    s = str(val or "").strip()
    if ":" in s:
        parts = s.split(":")
        try:
            return int(parts[0]) * 100 + (int(parts[1]) if len(parts) > 1 else 0)
        except ValueError:
            return 1500
    digits = "".join(ch for ch in s if ch.isdigit())
    return int(digits[:4]) if len(digits) >= 4 else (int(digits) if digits else 1500)

def fmt_hhmm(hhmm: int) -> str:
    return f"{hhmm // 100:02d}:{hhmm % 100:02d}"

def _clamp_i(v: int, hi: int) -> int:
    return max(0, min(hi, v))

def norm_hms(raw: Any, default: str = "15:00:00", *, clamp_range: tuple[int, int] | None = None) -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default
    ss = 0
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        hm = parse_hhmm(raw)
    else:
        s = str(raw).strip()
        if ":" in s:
            parts = s.split(":")
            try:
                hm = _clamp_i(int(parts[0]), 23) * 100 + (_clamp_i(int(parts[1]), 59) if len(parts) > 1 else 0)
                ss = _clamp_i(int(parts[2][:2]), 59) if len(parts) > 2 and parts[2][:2].isdigit() else 0
            except ValueError:
                return default
        else:
            digits = "".join(ch for ch in s if ch.isdigit())
            if len(digits) >= 6:
                hm, ss = _clamp_i(int(digits[:2]), 23) * 100 + _clamp_i(int(digits[2:4]), 59), _clamp_i(int(digits[4:6]), 59)
            else:
                hm = parse_hhmm(s)
    if clamp_range:
        hm = max(clamp_range[0], min(clamp_range[1], hm))
        if 1130 < hm < 1300:
            hm, ss = 1300, 0
    return f"{_clamp_i(hm // 100, 23):02d}:{_clamp_i(hm % 100, 59):02d}:{ss:02d}"

def elapsed_trading_minutes(hms_or_hm: Any) -> int:
    hm = parse_hhmm(hms_or_hm)
    if hm < 930:
        return 0
    if hm <= 1130:
        return max(1, (hm // 100 - 9) * 60 + (hm % 100 - 30))
    if hm < 1300:
        return 120
    return 240 if hm >= 1500 else min(240, 120 + (hm // 100 - 13) * 60 + (hm % 100))

def live_quote_phase(hms_or_hm: Any) -> str:
    hm = parse_hhmm(hms_or_hm)
    return "post_close" if hm >= 1500 else ("pre_open" if hm < 925 else ("open_auction" if hm < 930 else "intraday"))

def advance_trading_time(
    cur_time: str, *, step: str | None = None, minutes: int | None = None, target_time: str | None = None,
    min_hm: int = 915, jump_targets: frozenset[str] = _DEFAULT_JUMP_TARGETS, auction_step: bool = False,
) -> tuple[str, bool]:
    cur_hm = parse_hhmm(cur_time)
    cur_hm = 1300 if 1130 < cur_hm < 1300 else cur_hm
    s = str(step or "").strip().lower()
    s_hhmm = s[:5] if len(s) >= 5 and s[2:3] == ":" else s
    if target_time or s_hhmm in jump_targets or s in ("close", "15:00", "15:00:00"):
        if s in ("close", "15:00", "15:00:00") and not target_time:
            return "15:00:00", True
        tgt = max(cur_hm, max(min_hm, min(1500, parse_hhmm(target_time or s_hhmm))))
        if 1130 < tgt < 1300:
            tgt = 1300 if cur_hm >= 1130 else 1130
        return f"{tgt // 100:02d}:{tgt % 100:02d}:00", tgt >= 1500
    delta = max(1, int(minutes if minutes is not None else (int(s[:-1].lstrip("+")) if s.endswith("m") and s[:-1].lstrip("+").isdigit() else 15)))
    if cur_hm < 925:
        if auction_step and cur_hm >= 915:
            hh, mm = divmod(min(565, (cur_hm // 100) * 60 + (cur_hm % 100) + delta), 60)
            return f"{hh:02d}:{mm:02d}:00", False
        return "09:25:00", False
    if cur_hm < 930:
        return "09:30:00", False
    cont = (cur_hm // 100 - 9) * 60 + (cur_hm % 100 - 30) if cur_hm <= 1130 else 120 + (cur_hm // 100 - 13) * 60 + (cur_hm % 100)
    nxt = min(240, cont + delta)
    hh, mm = divmod((570 + nxt) if nxt <= 120 else (780 + nxt - 120), 60)
    return f"{hh:02d}:{mm:02d}:00", nxt >= 240

def code6(ts_code: str) -> str:
    return str(ts_code or "").strip().upper().partition(".")[0]

def glb_to_ts(raw: Any) -> str:
    if not (s := str(raw or "").strip()):
        return ""
    low = s.lower()
    return f"{low[2:8]}.{low[:2].upper()}" if (low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit()) else normalize_ts_code(s)

def ts_to_glb(raw: Any) -> str | None:
    if not (s := str(raw or "").strip()):
        return None
    low = s.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8 and low[2:8].isdigit():
        return low[:8]
    body, _, sfx = normalize_ts_code(s).partition(".")
    return (sfx.lower() + body) if (len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ")) else None

def is_index_code(code: Any) -> bool:
    body, _, sfx = glb_to_ts(code).partition(".")
    if len(body) != 6 or not body.isdigit():
        return False
    return body.startswith(("000", "880", "881")) if sfx == "SH" else (body.startswith("399") if sfx == "SZ" else (not sfx and body.startswith(("880", "881"))))

def finite_float(v: Any) -> float | None:
    try:
        return f if math.isfinite(f := float(v)) else None
    except (TypeError, ValueError):
        return None

def num_cast(val: Any, cast: type = float, default: Any = None, dec: int | None = None, min_val: float | None = None) -> Any:
    if val is None:
        return default
    try:
        v = cast(val)
    except (TypeError, ValueError):
        return default
    if min_val is not None:
        v = max(min_val, v)
    return round(v, dec) if dec is not None else v

def calc_return_pct(equity: float, base: float) -> float:
    return round((equity / base - 1.0) * 100.0, 2) if base > 0 else 0.0

def floor5(raw: float) -> int:
    return int((float(raw) + 1e-9) // 5) * 5

def cap_from_regime_sent(reg_state: Any, sent_stage: Any) -> tuple[int, int]:
    base_pct = 70 if reg_state == "多" else (30 if reg_state == "空" else 50)
    cap_pct = floor5(float(base_pct) * (0.8 if sent_stage == "退潮" else 1.0))
    return base_pct, (min(cap_pct, 20) if (reg_state == "空" and sent_stage in ("退潮", "冰点")) else cap_pct)

def read_json_ro(path: Path | None, default: Any = None, *, allow_gz: bool = True) -> Any:
    if path is None:
        return copy.deepcopy(default)
    try:
        for cand in ((path, Path(f"{path}.gz")) if allow_gz else (path,)):
            if not cand.is_file():
                continue
            if cand.suffix == ".gz":
                with gzip.open(cand, "rt", encoding="utf-8") as fh:
                    raw = fh.read()
            else:
                raw = cand.read_text(encoding="utf-8")
            return json.loads(raw) if raw.strip() else copy.deepcopy(default)
    except (OSError, ValueError):
        pass
    return copy.deepcopy(default)

def read_jsonl_safe(path: Path, *, limit: int | None = None, reverse: bool = False, trade_date: str | None = None) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    except OSError:
        return []
    want_td, out = (norm_date8(trade_date) if trade_date else ""), []
    for ln in (reversed(lines) if reverse else lines):
        if not (s := ln.strip()):
            continue
        try:
            rec = json.loads(s)
        except ValueError:
            continue
        if isinstance(rec, dict) and (not want_td or norm_date8(rec.get("trade_date")) == want_td):
            out.append(rec)
            if limit is not None and len(out) >= limit:
                break
    return out

def rows_as_dicts(cur: Any) -> list[dict[str, Any]]:
    cols = [d[0] for d in (cur.description or [])]
    return [dict(zip(cols, row)) for row in cur.fetchall()]

def open_db(ctx_or_md: Any, name: str) -> Any | None:
    fn = getattr(getattr(ctx_or_md, "ctx", ctx_or_md), "db_read", None)
    if not callable(fn):
        return None
    try:
        return fn(name)
    except Exception:  # noqa: BLE001
        return None

def db_query(ctx_or_md: Any, db_name: str, sql: str, params: Iterable[Any] = (), *, as_dicts: bool = False, one: bool = False) -> Any:
    if (conn := open_db(ctx_or_md, db_name)) is None:
        return None if one else []
    try:
        with contextlib.closing(conn):
            cur = conn.execute(sql, tuple(params))
            if as_dicts:
                rows = rows_as_dicts(cur)
                return (rows[0] if rows else None) if one else rows
            return cur.fetchone() if one else cur.fetchall()
    except Exception:  # noqa: BLE001
        return None if one else []

def pending_rem(po: dict[str, Any]) -> int:
    return max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))

def append_equity_point(state: dict[str, Any], date8: str, time_hms: str, eq: dict[str, Any], *, max_len: int | None = None, replace_same_date: bool = False) -> dict[str, Any]:
    pt = {"date": date8, "time": time_hms, "equity": eq["equity"], "cash": eq["cash"], "market_value": eq["market_value"], "return_pct": calc_return_pct(eq["equity"], float(state.get("initial_cash") or DEFAULT_INITIAL_CASH))}
    curve = state.setdefault("equity_curve", [])
    if replace_same_date and curve and isinstance(curve[-1], dict) and curve[-1].get("date") == date8:
        curve[-1] = pt
    else:
        curve.append(pt)
    if max_len is not None and len(curve) > max_len:
        state["equity_curve"] = curve[-max_len:]
    return pt

def find_cond(state: dict[str, Any], cond_id: str) -> dict[str, Any] | None:
    cid = str(cond_id or "")
    return next((co for co in (state.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("cond_id") or co.get("id") or "") == cid), None)

def active_conds(state: dict[str, Any], ts_code: str | None = None) -> list[dict[str, Any]]:
    want = normalize_ts_code(ts_code) if ts_code else ""
    return [co for co in (state.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() == "ACTIVE" and (not want or normalize_ts_code(str(co.get("ts_code") or "")) == want)]

def open_conds(state: dict[str, Any], ts_code: str | None = None) -> list[dict[str, Any]]:
    want = normalize_ts_code(ts_code) if ts_code else ""
    return [co for co in (state.get("cond_orders") or []) if isinstance(co, dict) and str(co.get("status") or "ACTIVE").upper() in ("ACTIVE", "QUEUED_T1") and (not want or normalize_ts_code(str(co.get("ts_code") or co.get("code") or "")) == want)]

def promote_queued_t1_conds(state: dict[str, Any], trade_date: str, avail_fn: Callable[..., int], *, ts_hms: str = "09:30:00") -> list[str]:
    td_d8 = norm_date8(trade_date)
    if len(td_d8) != 8:
        return []
    ts_iso = f"{date8_to_iso(td_d8)} {ts_hms[:8]}"
    positions = state.get("positions") or {}
    promoted: list[str] = []
    for co in (state.get("cond_orders") or []):
        if not isinstance(co, dict) or str(co.get("status") or "").upper() != "QUEUED_T1":
            continue
        cid = str(co.get("cond_id") or co.get("id") or "")
        if (vu_raw := co.get("valid_until")) and (vu_d8 := norm_date8(vu_raw)) and vu_d8 < td_d8:
            co["status"], co["closed_at"] = "EXPIRED", ts_iso
            continue
        code = normalize_ts_code(str(co.get("ts_code") or co.get("code") or ""))
        pos = positions.get(code) if isinstance(positions, dict) else None
        total_qty = int(pos.get("qty") or 0) if isinstance(pos, dict) else 0
        if str(co.get("side") or "SELL").upper() == "SELL" and total_qty <= 0:
            co["status"], co["closed_at"], co["cancel_reason"] = "CANCELLED", ts_iso, "position_closed"
            continue
        avail = int(avail_fn(pos, td_d8, code, state=state)) if str(co.get("side") or "SELL").upper() == "SELL" else 1
        if avail > 0:
            c_qty = int(co.get("qty") or 0)
            if str(co.get("side") or "SELL").upper() == "SELL" and c_qty > avail:
                co.setdefault("orig_qty", c_qty)
                co["qty"], co["adjusted_at"], co["adjust_reason"] = avail, ts_iso, "t1_unlock_clamped"
            co["status"], co["activated_at"] = "ACTIVE", ts_iso
            promoted.append(cid)
    return promoted

def make_pending_rec(order_id: str, ts_code: str, name: str, side: str, qty: int, price: float, order_type: str, trade_date: str, created_at: str, *, status: str = "REPORTED", tif: str = "DAY", filled_qty: int = 0, filled_price: float | None = None, note: str = "", **extra: Any) -> dict[str, Any]:
    return {
        "order_id": order_id, "ts_code": ts_code, "name": name, "side": side, "qty": qty, "filled_qty": filled_qty,
        "price": round_price(price, ts_code), "order_type": order_type, "trade_date": trade_date, "created_at": created_at,
        "status": status, "tif": tif, "note": str(note or ""),
        **({"filled_price": filled_price} if filled_price is not None else {}),
        **{k: v for k, v in extra.items() if v is not None},
    }

def update_partial_fill(po: dict[str, Any], fill_qty: int, fill_price: float, ts_code: str) -> tuple[int, float, int]:
    prev_fq, prev_fp = int(po.get("filled_qty") or 0), float(po.get("filled_price") or 0.0)
    new_fq = prev_fq + int(fill_qty)
    vwap = round_price((prev_fq * prev_fp + int(fill_qty) * float(fill_price)) / new_fq, ts_code) if new_fq > 0 else float(fill_price)
    return new_fq, vwap, max(0, int(po.get("qty") or 0) - new_fq)

def resolve_order_qty_core(state: dict[str, Any], ts_code: str, side: str, qty_in: int | None, position_pct: float | None, ref_price: float | None, avail_fn: Callable[[], int]) -> int:
    if qty_in is not None and int(qty_in) > 0:
        return int(qty_in)
    if position_pct is not None and float(position_pct) > 0:
        frac = min(1.0, float(position_pct))
        if side == "BUY":
            avail_cash = max(0.0, float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0))
            return int((avail_cash * frac * 0.998) // (ref_price * 100.0)) * 100 if (ref_price and ref_price > 0) else 0
        avail = avail_fn()
        return avail if frac >= 0.99 else (min(avail, max(100, int((avail * frac) // 100) * 100)) if avail >= 100 else avail)
    return 0

def _bar_qfq_affine(dbar: dict[str, Any] | None) -> tuple[float, float]:
    if not isinstance(dbar, dict):
        return 1.0, 0.0
    rc, ac = float(dbar.get("raw_close") or 0.0), float(dbar.get("close") or 0.0)
    rh, rl = float(dbar.get("raw_high") or 0.0), float(dbar.get("raw_low") or 0.0)
    ah, al = float(dbar.get("high") or 0.0), float(dbar.get("low") or 0.0)
    if rc <= 0 or ac <= 0 or (abs(ac - rc) <= 1e-6 and abs(ah - rh) <= 1e-6):
        return 1.0, 0.0
    s = ((ah - al) / (rh - rl)) if (rh - rl > 1e-4 and ah > al) else (ac / rc)
    return s, ac - rc * s


def make_price_series_fn(
    md: Any, *, limit: int = 60, session_id: str = "default",
    as_of_date: str | None = None, as_of_time: str | None = None,
) -> Callable[[str, str, str], list[dict[str, Any]]]:
    ad8 = norm_date8(as_of_date) if as_of_date else ""
    ahms = norm_hms(as_of_time, "15:00:00") if as_of_time else "15:00:00"
    ahm = parse_hhmm(ahms)

    def _fetch(code: str, s8: str, e8: str) -> list[dict[str, Any]]:
        s_d8, e_d8 = norm_date8(s8), norm_date8(e8)
        eff_e8 = min(e_d8, ad8) if (ad8 and e_d8) else (ad8 or e_d8)
        if not eff_e8 or (s_d8 and eff_e8 < s_d8):
            return []
        if ad8 and eff_e8 == ad8 and ahm < 1500 and hasattr(md, "get_bars_with_intraday_synthesis"):
            pack = md.get_bars_with_intraday_synthesis(code, ad8, ahms, limit=limit, adjust="qfq_at_asof", session_id=session_id)
            return [b for b in (pack.get("bars") or []) if isinstance(b, dict) and s_d8 <= norm_date8(b.get("trade_date")) <= eff_e8]
        return [b for b in md.get_daily_bars(code, eff_e8, limit=limit, adjust="qfq_at_asof", session_id=session_id) if s_d8 <= norm_date8(b.get("trade_date")) <= eff_e8]

    def _intraday_window_bar(code: str, d8: str, *, min_hm: int | None = None, max_hm: int | None = None, ref_daily_bar: dict[str, Any] | None = None) -> dict[str, Any] | None:
        if not hasattr(md, "get_intraday_bars"):
            return None
        td = norm_date8(d8)
        cap = min(max_hm if max_hm is not None else 1500, ahm if (ad8 and td == ad8) else 1500)
        ibars = [b for b in (md.get_intraday_bars(code, td, as_of_time=cap, freq="auto", session_id=session_id).get("bars") or []) if isinstance(b, dict)]
        if min_hm is not None:
            ibars = [b for b in ibars if int(b.get("hhmm") or 0) >= min_hm]
        if max_hm is not None:
            ibars = [b for b in ibars if int(b.get("hhmm") or 0) <= max_hm]
        if not ibars:
            return None
        r_hi = max(float(b.get("raw_high") or b.get("high") or 0.0) for b in ibars)
        r_lo = min(float(b.get("raw_low") or b.get("low") or r_hi) for b in ibars)
        r_op, r_cl = float(ibars[0].get("raw_open") or ibars[0].get("open") or r_lo), float(ibars[-1].get("raw_close") or ibars[-1].get("close") or r_hi)
        s_q, b_q = _bar_qfq_affine(ref_daily_bar)
        op, hi, lo, cl = round(r_op * s_q + b_q, 4), round(r_hi * s_q + b_q, 4), round(r_lo * s_q + b_q, 4), round(r_cl * s_q + b_q, 4)
        return {"trade_date": td, "open": op, "high": hi, "low": lo, "close": cl, "raw_open": r_op, "raw_high": r_hi, "raw_low": r_lo, "raw_close": r_cl}

    _fetch.intraday_window_bar = _intraday_window_bar  # type: ignore[attr-defined]
    return _fetch

_REV_WRITTEN_RE = re.compile(
    r"(?:(?:本文件|本文|本篇|实际)?(?:写于|补写于|撰写于?|生成于?|执行于|实际执行)|(?:写作|撰写|生成|本次执行|执行)(?:日期|时间|时点)|消息面(?:已)?覆盖至|^(?:>\s*|\s*[-*]?\s*)(?:generated_at|created))\*{0,2}\s*(?:[:：]\s*)?\*{0,2}\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|(?<!\d)\d{1,2}[-/]\d{1,2}(?!\d))(?:\s+(\d{1,2}:\d{2}(?::\d{2})?))?",
    re.I | re.M,
)
_REV_WK_RE = re.compile(r"周末版|周末延后|延后执行|假期延后|周末消息面\s*[（(]?\s*\d{1,2}[-/]\d{1,2}|周末补[^\n]{0,6}场")
_REV_FREEZE_RE = re.compile(
    r"(?:收盘定格|盘后定格|定格(?:时间|时点|于)?|数据(?:截止|截至|定格))\*{0,2}\s*(?:[:：]?\s*)\*{0,2}(?:(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2})\s+)?(\d{1,2}:\d{2}(?::\d{2})?)",
    re.I,
)
_REV_INCR_RE = re.compile(
    r"(?:盘后|晚间|夜盘|夜间)增量(?:[^\n]{0,32}?(?:至|截至|更新至|覆盖至|定格)?\s*(?:(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2})\s+)?(\d{1,2}:\d{2}(?::\d{2})?))?",
    re.I,
)
_REV_POSTCLOSE_RE = re.compile(r"盘后(?:迎|叠加|公告|澄清|发布|消息|催化|利好|利空|突发|快讯)|晚间(?:澄清|公告|消息|发布|催化|突发|快讯)")


def _parse_rev_date_iso(raw_dt: str, d8: str) -> str:
    if not raw_dt:
        return ""
    parts = [int(p) for p in raw_dt.replace("/", "-").split("-")]
    if len(parts) == 3:
        return f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"
    if len(parts) == 2 and len(d8) == 8:
        return f"{int(d8[:4]) + (1 if int(d8[4:6]) == 12 and parts[0] == 1 else 0):04d}-{parts[0]:02d}-{parts[1]:02d}"
    return ""


def filter_daily_review_pit(fpath: Path, d8: str, fname: str, *, as_of_date: str = "", as_of_time: str = "") -> dict[str, Any]:
    iso = date8_to_iso(d8)
    text = fpath.read_text(encoding="utf-8")
    lns = text.splitlines()
    hdr = "\n".join(lns[:60] + lns[60:][-20:])
    m_dt, m_wk = _REV_WRITTEN_RE.search(hdr), _REV_WK_RE.search(hdr)
    written_iso = _parse_rev_date_iso(m_dt.group(1), d8) if m_dt else ""
    raw_tm = norm_hms(m_dt.group(2), "20:00:00") if (m_dt and m_dt.group(2)) else ""
    ad8, ahms = norm_date8(as_of_date), norm_hms(as_of_time, "15:00:00")
    w_d8 = norm_date8(written_iso)
    if (w_d8 and w_d8 > d8) or m_wk:
        lbl = written_iso if (w_d8 and w_d8 > d8) else (m_wk.group(0) if m_wk else "delayed")
        w_at = f"{written_iso} {raw_tm}".strip() if written_iso else lbl
        if not ad8 or (w_d8 and (ad8 < w_d8 or (ad8 == w_d8 and raw_tm and ahms < raw_tm))) or (not w_d8 and ad8 <= d8):
            return {"found": True, "trade_date": d8, "filename": fname, "content": "", "future_filtered": True, "written_date": lbl, "written_at": w_at, "notice": f"该日复盘含事后/周末补写标记（{lbl}，晚于 {iso}），已拦截以防未来消息泄露。"}
    cutoffs: list[tuple[str, str, str, str]] = []
    if w_d8 == d8 and raw_tm:
        cutoffs.append((w_d8, raw_tm, f"{written_iso} {raw_tm}", "生成时点"))
    for mf in _REV_FREEZE_RE.finditer(text):
        f_iso = _parse_rev_date_iso(mf.group(1) or "", d8) or iso
        f_hms = norm_hms(mf.group(2), "16:00:00")
        if fd8 := norm_date8(f_iso):
            cutoffs.append((fd8, f_hms, f"{f_iso} {f_hms}", "收盘定格"))
    for mi in _REV_INCR_RE.finditer(text):
        i_iso = _parse_rev_date_iso(mi.group(1) or "", d8) or iso
        i_hms = norm_hms(mi.group(2), "21:30:00") if mi.group(2) else "21:30:00"
        id8 = norm_date8(i_iso) or d8
        if not mi.group(1) and mi.group(2) and i_hms < "06:00:00" and len(id8) == 8:
            with contextlib.suppress(ValueError):
                nxt_dt = _dt.datetime.strptime(id8, "%Y%m%d").date() + _dt.timedelta(days=1)
                id8, i_iso = nxt_dt.strftime("%Y%m%d"), nxt_dt.isoformat()
        cutoffs.append((id8, i_hms, f"{i_iso} {i_hms}", "盘后增量"))
    cross_day_cuts = [c for c in cutoffs if c[0] > d8]
    if not ad8 and cross_day_cuts:
        cd8, _chms, clbl, ckind = max(cross_day_cuts, key=lambda x: (x[0], x[1]))
        return {"found": True, "trade_date": d8, "filename": fname, "content": "", "future_filtered": True, "written_date": date8_to_iso(cd8), "written_at": clbl, "notice": f"该日复盘含跨日{ckind}（截至 {clbl}，晚于 {iso}），已拦截以防未来消息泄露。"}
    if ad8:
        if ad8 < d8:
            return {"found": True, "trade_date": d8, "filename": fname, "content": "", "future_filtered": True, "written_date": iso, "written_at": iso, "notice": f"当前仿真时点 {date8_to_iso(ad8)} {ahms} 早于复盘日 {iso}，已拦截。"}
        with contextlib.suppress(OSError, ValueError):
            mdt = _dt.datetime.fromtimestamp(fpath.stat().st_mtime, tz=TZ_SH)
            md8_s, mhms_s = mdt.strftime("%Y%m%d"), mdt.strftime("%H:%M:%S")
            gap_days = (_dt.datetime.strptime(md8_s, "%Y%m%d").date() - _dt.datetime.strptime(d8, "%Y%m%d").date()).days
            if 0 <= gap_days <= 14:
                cutoffs.append((md8_s, mhms_s, mdt.strftime("%Y-%m-%d %H:%M:%S"), "落盘时点"))
        if cutoffs:
            eff_wd8, eff_whms, src_lbl, kind_lbl = max(cutoffs, key=lambda x: (x[0], x[1]))
            if (ad8, ahms) < (eff_wd8, eff_whms):
                return {"found": True, "trade_date": d8, "filename": fname, "content": "", "future_filtered": True, "written_date": date8_to_iso(eff_wd8), "written_at": src_lbl, "notice": f"该日复盘含{kind_lbl} {src_lbl}（晚于当前仿真时间 {date8_to_iso(ad8)} {ahms}），已拦截盘后/晚间未来信息；推进至次一交易日或晚于该时点后解锁。"}
        if ad8 == d8 and ahms < "19:00:00" and _REV_POSTCLOSE_RE.search(text):
            w_post = f"{iso} 19:00:00"
            return {"found": True, "trade_date": d8, "filename": fname, "content": "", "future_filtered": True, "written_date": iso, "written_at": w_post, "notice": f"该日复盘正文包含盘后/晚间公告或澄清信息（当前仿真时间 {iso} {ahms}），已拦截以防盘后消息提前泄露。"}
    return {"found": True, "trade_date": d8, "filename": fname, "content": text, "future_filtered": False}

def build_open_0930_bar(md: Any, pack: dict[str, Any], code: str, d8: str, session_id: str = "default") -> dict[str, Any] | None:
    auc = md.get_auction_series(code, d8, as_of_time="09:25:59", session_id=session_id) if hasattr(md, "get_auction_series") else []
    op, auc_lots = 0.0, 0.0
    if auc and isinstance(auc[-1], dict) and float(auc[-1].get("price") or 0.0) > 0:
        op, auc_lots = float(auc[-1]["price"]), max(0.0, float(auc[-1].get("matched") or auc[-1].get("volume") or 0.0))
    if op <= 0:
        intra = pack.get("intraday_bars") or []
        if intra and isinstance(intra[0], dict) and int(intra[0].get("hhmm") or 0) <= 935 and float(intra[0].get("open") or 0.0) > 0:
            op = float(intra[0]["open"])
    if op <= 0 and isinstance(tbar := pack.get("today_bar"), dict):
        op = float(tbar.get("raw_open") if tbar.get("raw_open") is not None else (tbar.get("open") or 0.0))
    if op <= 0:
        return None
    bar: dict[str, Any] = {"trade_date": d8, "hhmm": 930, "time": "09:30", "open": op, "high": op, "low": op, "close": op, "raw_open": op, "raw_high": op, "raw_low": op, "raw_close": op, "amount": round(op * auc_lots * 100.0, 2) if auc_lots > 0 else 0.0}
    if auc_lots > 0:
        bar["vol_lots"], bar["volume"] = round(auc_lots, 2), round(auc_lots * 100.0, 2)
    return bar
