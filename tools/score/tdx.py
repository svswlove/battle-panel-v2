# -*- coding: utf-8 -*-
"""打分引擎 · eltdx（通达信协议）取数适配层。"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

HS300_GLB = "sh000300"


@dataclass
class Bar:
    date8: str
    close: float
    vol_lots: float
    amount: float = 0.0
    float_shares: float = 0.0


def glb_of(code6: str) -> str:
    c = code6.zfill(6)
    if c[:2] in ("43", "83", "87", "88", "92"):
        return "bj" + c
    return ("sh" if (c[0] == "6" or c[:2] in ("51", "56", "58", "11")) else "sz") + c


class TdxSource:
    name = "eltdx"

    def __init__(self, bars: int = 110, log: Optional[Callable[[str], None]] = None):
        self._client: Any = None
        self._bars = int(bars)
        self._log = log or (lambda _m: None)
        self.available = False
        self.reason = self.version = ""

    def open(self) -> bool:
        if self.available:
            return True
        try:
            import eltdx  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001
            self.reason = "eltdx 未安装（%s）" % type(exc).__name__
            return False
        try:
            t0 = time.time()
            self._client = eltdx.TdxClient()
            self._client.connect()
            self.available = True
            self.version = str(getattr(eltdx, "__version__", "") or "")
            self._log("eltdx 已连接（v%s，%.1fs）" % (self.version, time.time() - t0))
            return True
        except Exception as exc:  # noqa: BLE001
            self._client, self.available = None, False
            self.reason = "eltdx 连接失败（%s: %s）" % (type(exc).__name__, exc)
            return False

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001
                pass
            self._client = None
        self.available = False

    def __enter__(self) -> "TdxSource":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def universe(self) -> List[Dict[str, str]]:
        if not self.available:
            return []
        try:
            rows = self._client.codes.latest_stock_list()
        except Exception as exc:  # noqa: BLE001
            self._log("eltdx 代码表取回失败：%s" % exc)
            return []
        return [
            {"code6": c6, "ts_code": ts_code_of(c6), "name": str(getattr(r, "name", "") or "")}
            for r in rows if len(c6 := str(getattr(r, "code", "") or "")) == 6 and c6.isdigit()
        ]

    def daily(self, code6: str, count: Optional[int] = None) -> List[Bar]:
        if not self.available:
            return []
        try:
            res = self._client.bars.get(glb_of(code6), period="day", count=int(count or self._bars), adjust="qfq")
        except Exception:  # noqa: BLE001
            return []
        out: List[Bar] = []
        for b in list(getattr(res, "bars", ()) or ()):
            t = getattr(b, "time", None)
            if hasattr(t, "strftime"):
                try:
                    close = float(b.close)
                    if close > 0:
                        out.append(Bar(t.strftime("%Y%m%d"), close, float(getattr(b, "volume_lots", 0.0) or 0.0), float(getattr(b, "amount", 0.0) or 0.0)))
                except (TypeError, ValueError):
                    pass
        out.sort(key=lambda x: x.date8)
        return out

    def panel(self, codes6: List[str], count: Optional[int] = None, every: int = 500) -> Dict[str, List[Bar]]:
        out, t0 = {}, time.time()
        for i, code in enumerate(codes6, 1):
            if bars := self.daily(code, count):
                out[code] = bars
            if every and i % every == 0:
                self._log("eltdx 日线 %d/%d（%.0fs）" % (i, len(codes6), time.time() - t0))
        self._log("eltdx 日线取回 %d/%d 只，%.1fs" % (len(out), len(codes6), time.time() - t0))
        return out

    def profiles(self, codes6: List[str]) -> Dict[str, float]:
        if not self.available or not codes6:
            return {}
        try:
            table = self._client.helpers.stock_profile_table([glb_of(c) for c in codes6])
        except Exception as exc:  # noqa: BLE001
            self._log("eltdx 股本快照取回失败：%s" % exc)
            return {}
        out: Dict[str, float] = {}
        for row in list(getattr(table, "rows", ()) or ()):
            code6 = str(getattr(row, "code", "") or "").zfill(6)
            try:
                if len(code6) == 6 and (v := float(getattr(row, "circulating_shares", None) or 0.0)) > 0:
                    out[code6] = v
            except (TypeError, ValueError):
                pass
        return out

    def index_close(self, glb: str = HS300_GLB, count: int = 60) -> Tuple[Dict[str, float], str]:
        if not self.available:
            return {}, ""
        try:
            res = self._client.bars.get(glb, period="day", count=int(count))
        except Exception:  # noqa: BLE001
            return {}, ""
        out: Dict[str, float] = {}
        for b in list(getattr(res, "bars", ()) or ()):
            t = getattr(b, "time", None)
            if hasattr(t, "strftime"):
                try:
                    out[t.strftime("%Y%m%d")] = float(b.close)
                except (TypeError, ValueError):
                    pass
        return out, ("eltdx:%s" % glb) if out else ""


def ts_code_of(code6: str) -> str:
    c = code6.zfill(6)
    return c + (".SH" if c[0] == "6" else (".SZ" if c[0] in "03" else ".BJ"))
