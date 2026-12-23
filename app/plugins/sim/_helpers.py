# -*- coding: utf-8 -*-
"""app/plugins/sim/_helpers.py · sim 插件共享纯工具原语（时间/代码/只读IO/DB/账本状态辅助）。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import gzip
import json
import math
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

def make_price_series_fn(md: Any, *, limit: int = 60, session_id: str = "default") -> Callable[[str, str, str], list[dict[str, Any]]]:
    return lambda code, s8, e8: [b for b in md.get_daily_bars(code, e8, limit=limit, adjust="raw", session_id=session_id) if b["trade_date"] >= norm_date8(s8)]
