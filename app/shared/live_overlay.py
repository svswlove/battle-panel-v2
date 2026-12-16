# -*- coding: utf-8 -*-
"""跨插件实时行情叠加与板块涨幅聚合共享工具层（纯函数，零直连 DB/网络/写盘）。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from app.shared.codes import suffix_of
from app.shared.panel_io import read_panel
from app.shared.values import as_float, is_finite

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")
_EMPTY_SNAPSHOT: Dict[str, Any] = {
    "trade_date": None, "asof": None, "phase": "unknown",
    "frozen_close": False, "source": "live_quotes:empty", "count": 0, "quotes": {},
}


def _fallback_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if hasattr(value, "strftime"):
        try:
            return str(value.strftime("%Y%m%d"))
        except Exception:  # noqa: BLE001
            return None
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return None
    return d8


def _parse_code_parts(code: Any) -> Tuple[str, Optional[str], Optional[str], Optional[str]]:
    raw = str(code or "").strip()
    if not raw:
        return "", None, None, None
    low = raw.lower()
    if len(low) == 8 and low[:2] in ("sh", "sz", "bj") and low[2:].isdigit():
        return raw, f"{low[2:]}.{low[:2].upper()}", low, low[:2].upper()
    body, dot, suffix = raw.partition(".")
    body, sfx_u = body.strip(), suffix.strip().upper()
    if dot and len(body) == 6 and body.isdigit() and sfx_u in ("SH", "SZ", "BJ"):
        return raw, f"{body}.{sfx_u}", f"{sfx_u.lower()}{body}", sfx_u
    if not dot and len(body) == 6 and body.isdigit():
        inferred = suffix_of(body)
        if inferred:
            return raw, f"{body}.{inferred}", f"{inferred.lower()}{body}", None
    return raw, None, None, (sfx_u if dot and sfx_u else None)


def should_overlay(ctx: Any, solidified_date: Any, now: Optional[datetime] = None) -> Tuple[bool, str]:
    """判定某固化产物的日期是否需要叠加实时/收盘定格行情。"""
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "should_overlay_live", None) if tc is not None else None
    if callable(fn):
        for args in (((solidified_date,), {"now": now} if now is not None else {}), ((solidified_date, now), {})):
            try:
                res = fn(*args[0], **args[1])
                if isinstance(res, tuple) and len(res) == 2:
                    return bool(res[0]), str(res[1])
                break
            except TypeError:
                continue
            except Exception:  # noqa: BLE001
                break
    cur = now or datetime.now()
    is_td_fn = getattr(tc, "is_trading_day", None) if tc is not None else None
    try:
        is_td = bool(is_td_fn(cur.date())) if callable(is_td_fn) else (cur.weekday() < 5)
    except Exception:  # noqa: BLE001
        is_td = cur.weekday() < 5
    if not is_td:
        return False, "non_trading"
    hm = (cur.hour, cur.minute)
    if hm < (9, 25):
        return False, "pre_open"
    sol8 = _fallback_date8(solidified_date)
    if sol8 is not None and sol8 >= cur.strftime("%Y%m%d"):
        return False, "post_close_solidified"
    return True, ("intraday" if hm < (15, 0) else "post_close_transition")


def get_live_snapshot(
    ctx: Any, codes: Optional[Iterable[Any]] = None, *,
    include_etf: bool = False, allow_fetch: bool = True, wait_s: float = 0.0,
    now: Optional[datetime] = None, for_date: Optional[str] = None,
) -> Dict[str, Any]:
    """安全调用 ctx.quotes.live_snapshot(...)；未声明权限或旧 mock 缺接口时返空快照。"""
    try:
        q_facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        q_facade = None
    fn = getattr(q_facade, "live_snapshot", None) if q_facade is not None else None
    if not callable(fn):
        return dict(_EMPTY_SNAPSHOT, quotes={})
    kwargs: Dict[str, Any] = {"include_etf": include_etf, "allow_fetch": allow_fetch, "wait_s": wait_s}
    if now is not None:
        kwargs["now"] = now
    if for_date is not None:
        kwargs["for_date"] = for_date
    try:
        snap = fn(codes, **kwargs) if codes is not None else fn(**kwargs)
    except TypeError:
        try:
            snap = fn(codes) if codes is not None else fn()
        except Exception:  # noqa: BLE001
            return dict(_EMPTY_SNAPSHOT, quotes={})
    except Exception:  # noqa: BLE001
        return dict(_EMPTY_SNAPSHOT, quotes={})
    return snap if isinstance(snap, dict) and isinstance(snap.get("quotes"), dict) else dict(_EMPTY_SNAPSHOT, quotes={})


def build_quote_index(quotes_map: Optional[Mapping[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """把 {ts_code: rec} 建为 O(1) 多键索引（支持 600519.SH / sh600519 / 600519）。"""
    idx: Dict[str, Dict[str, Any]] = {}
    if not isinstance(quotes_map, Mapping):
        return idx
    bare_preferred: set[str] = set()
    for raw_key, rec in quotes_map.items():
        if not isinstance(rec, dict):
            continue
        raw, ts_code, glb, _ = _parse_code_parts(raw_key)
        if not ts_code and rec.get("code"):
            _, ts_code, glb, _ = _parse_code_parts(rec.get("code"))
        for k in (raw, ts_code, glb):
            if k:
                idx[k] = rec
        if ts_code and "." in ts_code:
            body, _, sfx = ts_code.partition(".")
            if len(body) == 6 and body.isdigit():
                if suffix_of(body) == sfx:
                    idx[body] = rec
                    bare_preferred.add(body)
                elif body not in bare_preferred and body not in idx:
                    idx[body] = rec
    return idx


def lookup_quote(quotes_map: Optional[Mapping[str, Dict[str, Any]]], code: Any) -> Optional[Dict[str, Any]]:
    """按 600519.SH / sh600519 / 600519 查单条行情；显式交易所后缀不跨市误命中。"""
    if not isinstance(quotes_map, Mapping) or not quotes_map:
        return None
    raw, ts_code, glb, explicit_sfx = _parse_code_parts(code)
    if not raw:
        return None
    for key in (raw, ts_code, glb, raw.upper(), raw.lower()):
        if key:
            hit = quotes_map.get(key)
            if isinstance(hit, dict):
                return hit
    body = raw.split(".")[0]
    if len(body) == 8 and body[:2].lower() in ("sh", "sz", "bj"):
        body = body[2:]
    if len(body) == 6 and body.isdigit():
        hit = quotes_map.get(body)
        if isinstance(hit, dict):
            rec_code = str(hit.get("code") or "").upper()
            if explicit_sfx is None or not rec_code or rec_code.endswith(f".{explicit_sfx}"):
                return hit
    return None


def load_l2_track_live_pct(ctx: Any, target_date8: Any) -> Dict[str, float]:
    """从 amv_live_sector_track.json 取目标日末帧的 L2 板块真实涨幅。"""
    d8 = _fallback_date8(target_date8)
    doc = read_panel(ctx, "amv_live_sector_track") if d8 else None
    dates = doc.get("dates") if isinstance(doc, dict) else None
    pts = dates.get(d8) if isinstance(dates, dict) else None
    if not isinstance(pts, list) or not pts:
        return {}
    boards = next((pt["boards"] for pt in reversed(pts) if isinstance(pt, dict) and isinstance(pt.get("boards"), dict) and pt["boards"]), None)
    if not boards:
        return {}
    out: Dict[str, float] = {}
    for board_code, info in boards.items():
        if not isinstance(info, dict):
            continue
        val = next((c for k in ("chg_w", "change_pct", "chg_e") if (c := as_float(info.get(k))) is not None), None)
        if val is not None:
            out[str(board_code)] = round(val, 2)
    return out


def _quote_pct(rec: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(rec, dict):
        return None
    val = as_float(rec.get("pct"))
    return val if val is not None else as_float(rec.get("change_pct"))


def aggregate_board_pct(
    members_by_board: Mapping[str, Sequence[Any]], quote_index: Mapping[str, Dict[str, Any]], *,
    l2_track_pct: Optional[Mapping[str, Any]] = None, index_quotes: Optional[Mapping[str, Dict[str, Any]]] = None,
) -> Dict[str, float]:
    """零额外行情请求聚合各层级板块真实涨幅（L2 / L3 / CONCEPT / INDEX / ALL）。"""
    out: Dict[str, float] = {}
    if not isinstance(members_by_board, Mapping):
        return out
    idx_lookup = build_quote_index(index_quotes) if index_quotes else {}
    q_lookup = quote_index if isinstance(quote_index, Mapping) else {}
    l2_map = l2_track_pct if isinstance(l2_track_pct, Mapping) else {}
    for raw_board, members in members_by_board.items():
        bc = str(raw_board or "").strip()
        if not bc:
            continue
        if bc == "ALL":
            pct = _quote_pct(lookup_quote(idx_lookup, "880008.SH") or lookup_quote(q_lookup, "880008.SH"))
            if pct is not None:
                out[bc] = round(pct, 2)
            continue
        idx_pct = _quote_pct(lookup_quote(idx_lookup, bc))
        if idx_pct is not None:
            out[bc] = round(idx_pct, 2)
            continue
        if bc in l2_map and is_finite(l2_map[bc]):
            out[bc] = round(float(l2_map[bc]), 2)
            continue
        vals = [p for m in (members or ()) if (p := _quote_pct(lookup_quote(q_lookup, m))) is not None]
        if vals:
            out[bc] = round(sum(vals) / len(vals), 2)
    return out
