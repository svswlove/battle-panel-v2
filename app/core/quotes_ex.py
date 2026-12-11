# -*- coding: utf-8 -*-
"""独立扩展行情门面（eltdx.MacExClient，端口 7727，与 A 股 7709 完全隔离）。

用于美日韩国际指数/外盘分时查询：
- 独立线程锁 `_EX_LOCK`，绝不触碰 `app/core/quotes.py` 的 A 股 `_CLIENT` / `_LOCK`；
- 独立连接 `MAC_EX_HOSTS`（7727 端口），与 A 股 7709 物理隔离、零通道竞争；
- 短连接 `with MacExClient(timeout=timeout)` + 全量异常兜底，永不向外抛异常。
"""
from __future__ import annotations

import logging
import math
import sys
import threading
from datetime import time as dt_time
from typing import Any, Callable, Dict, List, Optional, Sequence

from .paths import WS

logger = logging.getLogger(__name__)

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_INTL_MARKET = 12  # ExMarket.INTL_INDEX
DEFAULT_INTL_CODES: tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")
DEFAULT_EX_TIMEOUT_S = 4.0

_EX_LOCK = threading.Lock()


def _pos_float(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f <= 0.0:
        return None
    return f


def _fmt_hhmm(t: Any) -> str:
    if isinstance(t, dt_time):
        return f"{t.hour:02d}:{t.minute:02d}"
    s = str(t or "").strip()
    if len(s) >= 5 and s[2] == ":":
        return s[:5]
    return ""


def _default_mac_ex_client(timeout: float) -> Any:
    if str(ELTDX_DIR) not in sys.path:
        sys.path.append(str(ELTDX_DIR))
    from eltdx import MacExClient  # noqa: PLC0415

    return MacExClient(timeout=float(timeout))


def global_ex_ticks(
    codes: Sequence[str] = DEFAULT_INTL_CODES,
    *,
    market: int = DEFAULT_INTL_MARKET,
    timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """通过独立 7727 扩展行情通道批量拉取国际指数报价与分时曲线。

    返回 ``{code: {ok, code, name, pre_close, last_price, points, n_pts}}``；
    传输失败或扩展通道不可用时返回 ``{}``，绝不阻塞或影响 A 股 7709 通道。
    """
    code_list = [str(c).strip() for c in codes if str(c or "").strip()]
    if not code_list:
        return {}

    factory = client_factory or _default_mac_ex_client
    out: Dict[str, Dict[str, Any]] = {}

    with _EX_LOCK:
        try:
            with factory(float(timeout)) as client:
                quote_map: Dict[str, Any] = {}
                try:
                    qs = client.goods_quotes([(int(market), cd) for cd in code_list]) or []
                    for q in qs:
                        qcode = str(getattr(q, "code", "") or "").strip()
                        if qcode:
                            quote_map[qcode] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes failed: %s", exc)

                for cd in code_list:
                    try:
                        tc = client.goods_tick_chart(int(market), cd)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient tick_chart(%s) failed: %s", cd, exc)
                        continue
                    if tc is None:
                        continue

                    q = quote_map.get(cd)
                    q_fields = getattr(q, "fields", None) if q is not None else None
                    q_fields = q_fields if isinstance(q_fields, dict) else {}

                    pre_close = (
                        _pos_float(getattr(tc, "pre_close", None))
                        or _pos_float(q_fields.get("pre_close"))
                    )
                    last_price = (
                        _pos_float(getattr(tc, "close", None))
                        or _pos_float(q_fields.get("close"))
                    )
                    name = str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd)

                    raw_charts = getattr(tc, "charts", None) or []
                    points: List[Dict[str, Any]] = []
                    for pt in raw_charts:
                        hm = _fmt_hhmm(getattr(pt, "time", None))
                        px = _pos_float(getattr(pt, "price", None))
                        if hm and px is not None:
                            points.append({"t": hm, "price": px})

                    if last_price is None and points:
                        last_price = points[-1]["price"]

                    out[cd] = {
                        "ok": bool(points and pre_close),
                        "code": cd,
                        "name": name,
                        "pre_close": pre_close,
                        "last_price": last_price,
                        "points": points,
                        "n_pts": len(points),
                    }
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}

    return out
