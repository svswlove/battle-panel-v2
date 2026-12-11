# -*- coding: utf-8 -*-
"""跨插件实时行情叠加与板块涨幅聚合共享工具层（纯函数，零直连 DB/网络/写盘）。

所有数据读写均通过插件传入的 `ctx`（`ctx.trade_clock` / `ctx.quotes` / `ctx.panel_json`），
供 `selection` / `sector` / `watchlist` / `dashboard` / `alert` / `amv` / `intraday` /
`thermometer` / `ops` 等插件统一复用。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Dict, Iterable, Mapping, Optional, Sequence, Tuple

from app.shared.codes import suffix_of
from app.shared.panel_io import read_panel
from app.shared.values import as_float, is_finite

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")
_EMPTY_SNAPSHOT: Dict[str, Any] = {
    "trade_date": None,
    "asof": None,
    "phase": "unknown",
    "frozen_close": False,
    "source": "live_quotes:empty",
    "count": 0,
    "quotes": {},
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
    """解析代码为 `(raw, ts_code, glb, explicit_sfx)`。"""
    raw = str(code or "").strip()
    if not raw:
        return "", None, None, None
    low = raw.lower()
    if len(low) == 8 and low[:2] in ("sh", "sz", "bj") and low[2:].isdigit():
        body = low[2:]
        sfx = low[:2].upper()
        return raw, f"{body}.{sfx}", low, sfx
    body, dot, suffix = raw.partition(".")
    body = body.strip()
    sfx_u = suffix.strip().upper()
    if dot and len(body) == 6 and body.isdigit() and sfx_u in ("SH", "SZ", "BJ"):
        return raw, f"{body}.{sfx_u}", f"{sfx_u.lower()}{body}", sfx_u
    if not dot and len(body) == 6 and body.isdigit():
        inferred = suffix_of(body)
        if inferred:
            return raw, f"{body}.{inferred}", f"{inferred.lower()}{body}", None
    return raw, None, None, (sfx_u if dot and sfx_u else None)


def should_overlay(
    ctx: Any,
    solidified_date: Any,
    now: Optional[datetime] = None,
) -> Tuple[bool, str]:
    """判定某固化产物的日期是否需要叠加实时/收盘定格行情。

    优先委派 `ctx.trade_clock.should_overlay_live(solidified_date, now=now)`；
    mock `ctx` 缺失 `trade_clock` 时按本地时钟保守兜底，绝不抛异常。
    """
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "should_overlay_live", None) if tc is not None else None
    if callable(fn):
        try:
            res = fn(solidified_date) if now is None else fn(solidified_date, now=now)
            if isinstance(res, tuple) and len(res) == 2:
                return bool(res[0]), str(res[1])
        except TypeError:
            try:
                res = fn(solidified_date, now)
                if isinstance(res, tuple) and len(res) == 2:
                    return bool(res[0]), str(res[1])
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass

    cur = now or datetime.now()
    is_td_fn = getattr(tc, "is_trading_day", None) if tc is not None else None
    if callable(is_td_fn):
        try:
            is_td = bool(is_td_fn(cur.date()))
        except Exception:  # noqa: BLE001
            is_td = cur.weekday() < 5
    else:
        is_td = cur.weekday() < 5
    if not is_td:
        return False, "non_trading"
    hm = (cur.hour, cur.minute)
    if hm < (9, 25):
        return False, "pre_open"
    today8 = cur.strftime("%Y%m%d")
    sol8 = _fallback_date8(solidified_date)
    if sol8 is not None and sol8 >= today8:
        return False, "post_close_solidified"
    if hm < (15, 0):
        return True, "intraday"
    return True, "post_close_transition"


def get_live_snapshot(
    ctx: Any,
    codes: Optional[Iterable[Any]] = None,
    *,
    include_etf: bool = False,
    allow_fetch: bool = True,
    wait_s: float = 0.0,
    now: Optional[datetime] = None,
    for_date: Optional[str] = None,
) -> Dict[str, Any]:
    """安全调用 `ctx.quotes.live_snapshot(...)`；未声明权限或旧 mock 缺接口时返空快照。"""
    try:
        q_facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        q_facade = None
    fn = getattr(q_facade, "live_snapshot", None) if q_facade is not None else None
    if not callable(fn):
        return dict(_EMPTY_SNAPSHOT, quotes={})

    kwargs: Dict[str, Any] = {
        "include_etf": include_etf,
        "allow_fetch": allow_fetch,
        "wait_s": wait_s,
    }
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

    if not isinstance(snap, dict) or not isinstance(snap.get("quotes"), dict):
        return dict(_EMPTY_SNAPSHOT, quotes={})
    return snap


def build_quote_index(
    quotes_map: Optional[Mapping[str, Dict[str, Any]]],
) -> Dict[str, Dict[str, Any]]:
    """把 `{ts_code: rec}` 建为 O(1) 多键索引（支持 `600519.SH` / `sh600519` / `600519`）。

    裸 6 位键防串台规则：如 `000001.SH`（上证指数）与 `000001.SZ`（平安银行）同时存在，
    裸键 `"000001"` 优先绑定与 `suffix_of("000001")` 一致的 `000001.SZ`，带后缀/前缀键始终精确命中。
    """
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
        if raw:
            idx[raw] = rec
        if ts_code:
            idx[ts_code] = rec
        if glb:
            idx[glb] = rec
        if ts_code and "." in ts_code:
            body, _, sfx = ts_code.partition(".")
            if len(body) == 6 and body.isdigit():
                is_pref = suffix_of(body) == sfx
                if is_pref:
                    idx[body] = rec
                    bare_preferred.add(body)
                elif body not in bare_preferred and body not in idx:
                    idx[body] = rec
    return idx


def lookup_quote(
    quotes_map: Optional[Mapping[str, Dict[str, Any]]],
    code: Any,
) -> Optional[Dict[str, Any]]:
    """按 `600519.SH` / `sh600519` / `600519` 查单条行情；显式交易所后缀不跨市误命中。"""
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

    # 裸 6 位兜底：仅当未指定交易所后缀，或命中记录的交易所与请求一致时放行
    body = raw.split(".")[0]
    if len(body) == 8 and body[:2].lower() in ("sh", "sz", "bj"):
        body = body[2:]
    if len(body) == 6 and body.isdigit():
        hit = quotes_map.get(body)
        if isinstance(hit, dict):
            if explicit_sfx is None:
                return hit
            rec_code = str(hit.get("code") or "").upper()
            if not rec_code or rec_code.endswith(f".{explicit_sfx}"):
                return hit
    return None


def load_l2_track_live_pct(ctx: Any, target_date8: Any) -> Dict[str, float]:
    """从 `amv_live_sector_track.json` 取目标日末帧的 L2 板块真实涨幅（绝不使用 `amv_pct`）。

    字段优先级：`chg_w` → `change_pct` → `chg_e`；文件缺失/未声明权限/日期不符 → `{}`。
    """
    d8 = _fallback_date8(target_date8)
    if not d8:
        return {}
    doc = read_panel(ctx, "amv_live_sector_track")
    if not isinstance(doc, dict):
        return {}
    dates = doc.get("dates")
    if not isinstance(dates, dict):
        return {}
    pts = dates.get(d8)
    if not isinstance(pts, list) or not pts:
        return {}

    boards: Optional[Dict[str, Any]] = None
    for pt in reversed(pts):
        if isinstance(pt, dict) and isinstance(pt.get("boards"), dict) and pt["boards"]:
            boards = pt["boards"]
            break
    if not boards:
        return {}

    out: Dict[str, float] = {}
    for board_code, info in boards.items():
        if not isinstance(info, dict):
            continue
        val: Optional[float] = None
        for key in ("chg_w", "change_pct", "chg_e"):
            cand = as_float(info.get(key))
            if cand is not None:
                val = cand
                break
        if val is not None:
            out[str(board_code)] = round(val, 2)
    return out


def _quote_pct(rec: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(rec, dict):
        return None
    val = as_float(rec.get("pct"))
    if val is not None:
        return val
    return as_float(rec.get("change_pct"))


def aggregate_board_pct(
    members_by_board: Mapping[str, Sequence[Any]],
    quote_index: Mapping[str, Dict[str, Any]],
    *,
    l2_track_pct: Optional[Mapping[str, Any]] = None,
    index_quotes: Optional[Mapping[str, Dict[str, Any]]] = None,
) -> Dict[str, float]:
    """零额外行情请求聚合各层级板块真实涨幅（L2 / L3 / CONCEPT / INDEX / ALL）。

    优先级：
      1. `ALL` → `index_quotes["880008.SH"]`（或 `quote_index` 中的 `880008.SH`）
      2. `INDEX` 板块码命中 `index_quotes` → 指数真实涨幅
      3. `L2` 板块码命中 `l2_track_pct` → 盘中轨道真实涨幅
      4. 其余（L3 / CONCEPT / 自定义 `999xxx.TI` / 缺轨道的 L2）→ 有效成分股实时涨幅算术均值
         （0 有效成分则不写入返回字典，绝不伪造 0.0）。
    """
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

        # 1. 全A
        if bc == "ALL":
            rec = lookup_quote(idx_lookup, "880008.SH") or lookup_quote(q_lookup, "880008.SH")
            pct = _quote_pct(rec)
            if pct is not None:
                out[bc] = round(pct, 2)
            continue

        # 2. 指数直取
        idx_rec = lookup_quote(idx_lookup, bc)
        idx_pct = _quote_pct(idx_rec)
        if idx_pct is not None:
            out[bc] = round(idx_pct, 2)
            continue

        # 3. L2 轨道直取
        if bc in l2_map and is_finite(l2_map[bc]):
            out[bc] = round(float(l2_map[bc]), 2)
            continue

        # 4. 成分股算术均值
        vals: list[float] = []
        for member in (members or ()):
            qrec = lookup_quote(q_lookup, member)
            pct = _quote_pct(qrec)
            if pct is not None:
                vals.append(pct)
        if vals:
            out[bc] = round(sum(vals) / len(vals), 2)

    return out
