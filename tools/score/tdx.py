# -*- coding: utf-8 -*-
"""打分引擎 · eltdx（通达信协议）取数适配层

职责
    把「个股日线 / 前复权 / 成交额 / 指数日线 / 全 A 代码表」从 eltdx 取回来，供降级口径使用。
    只有这一个文件 import eltdx；其余模块一律通过它拿数据，方便整体替换数据源。

设计初心
    1. **可选依赖，不许硬依赖**：eltdx 需要本机能连通达信行情主站（7709）。拿不到就返回
       `available=False` + 原因，让上层把因子判成 `missing` 并重归一化权重——绝不抛出
       一个让人看不懂的 ImportError，也绝不拿空值冒充数据。
    2. **口径对齐**：`adjust="qfq"` 取前复权价（与 track_pool 的 `kline × factor` 同一语义：
       收益率/均线/相对强弱必须用复权价）；成交量用 `volume_lots`（手），成交额用 `amount`（元）。
       单位不猜——`volume_lots` 与 track_pool 的 `vol` 同为「手」，两者可以直接对表。
    3. 串行取数：eltdx 客户端的连接池不是为并发设计的，全 A 串行约 1.5 分钟，够收盘后用。
       并发省下的那一分钟不值得冒「取回半截数据」的风险。

上下游
    上游：`--data-dir` 里没有 amv_board / track_pool 时，sources.py 退到本模块。
    下游：sources.py（资金替代口径、趋势/量价替代口径、股票池兜底）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

#: 沪深300 的 eltdx 代码（20 日相对超额基准）
HS300_GLB = "sh000300"


@dataclass
class Bar:
    """一根日线（只留打分要用的字段，别把整条协议记录带进内存）。"""

    date8: str          # YYYYMMDD
    close: float        # 前复权收盘
    vol_lots: float     # 成交量（手）
    amount: float = 0.0  # 成交额（元）
    float_shares: float = 0.0  # 当日流通股本（股）；0 = 缺（换手率随之缺项）


def glb_of(code6: str) -> str:
    """6 位代码 → eltdx 全码（sh/sz/bj 前缀）。北交所号段按 92/43/83/87/88 判。"""
    c = code6.zfill(6)
    if c[:2] in ("43", "83", "87", "88", "92"):
        return "bj" + c
    if c[0] == "6" or c[:2] in ("51", "56", "58", "11"):
        return "sh" + c
    return "sz" + c


class TdxSource:
    """eltdx 只读取数器。`open()` 失败不抛异常，`available` 置 False 并记原因。"""

    name = "eltdx"

    def __init__(self, bars: int = 110, log: Optional[Callable[[str], None]] = None):
        self._client: Any = None
        self._bars = int(bars)
        self._log = log or (lambda _m: None)
        self.available = False
        self.reason = ""
        self.version = ""

    # ---------------------------------------------------------------- 生命周期
    def open(self) -> bool:
        """建连。失败原因落 `reason`（给 meta.degraded 用），不抛。"""
        if self.available:
            return True
        try:
            import eltdx  # noqa: PLC0415 - 懒引入：没装就降级，不在 import 期炸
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
        except Exception as exc:  # noqa: BLE001 - 连不上主站属于常态，不是错误
            self._client = None
            self.available = False
            self.reason = "eltdx 连接失败（%s: %s）" % (type(exc).__name__, exc)
            return False

    def close(self) -> None:
        if self._client is not None:
            try:
                self._client.close()
            except Exception:  # noqa: BLE001 - 关连接失败不影响产物
                pass
            self._client = None
        self.available = False

    def __enter__(self) -> "TdxSource":
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ---------------------------------------------------------------- 股票池
    def universe(self) -> List[Dict[str, str]]:
        """全 A 代码表（含名称）。取不到 → 空列表。

        用途：`--data-dir` 里连 ths_board.db 都没有时，股票池只能问行情源要。
        这时没有行业归属，板块因子必然缺——这是诚实的降级，不是缺陷。
        """
        if not self.available:
            return []
        try:
            rows = self._client.codes.latest_stock_list()
        except Exception as exc:  # noqa: BLE001
            self._log("eltdx 代码表取回失败：%s" % exc)
            return []
        out: List[Dict[str, str]] = []
        for r in rows:
            code6 = str(getattr(r, "code", "") or "")
            if len(code6) != 6 or not code6.isdigit():
                continue
            out.append({"code6": code6, "ts_code": ts_code_of(code6),
                        "name": str(getattr(r, "name", "") or "")})
        return out

    # ---------------------------------------------------------------- 日线
    def daily(self, code6: str, count: Optional[int] = None) -> List[Bar]:
        """单票最近 N 根前复权日线（升序）。失败 → 空列表（不补、不猜）。"""
        if not self.available:
            return []
        glb = glb_of(code6)
        n = int(count or self._bars)
        try:
            res = self._client.bars.get(glb, period="day", count=n, adjust="qfq")
        except Exception:  # noqa: BLE001 - 停牌/退市/无数据都可能抛，按缺项处理
            return []
        bars = list(getattr(res, "bars", ()) or ())
        out: List[Bar] = []
        for b in bars:
            t = getattr(b, "time", None)
            if not hasattr(t, "strftime"):
                continue
            try:
                close = float(b.close)
                vol = float(getattr(b, "volume_lots", 0.0) or 0.0)
                amount = float(getattr(b, "amount", 0.0) or 0.0)
            except (TypeError, ValueError):
                continue
            if close <= 0:
                continue
            out.append(Bar(t.strftime("%Y%m%d"), close, vol, amount))
        out.sort(key=lambda x: x.date8)
        return out

    def panel(self, codes6: List[str], count: Optional[int] = None,
              every: int = 500) -> Dict[str, List[Bar]]:
        """批量日线：{code6: [Bar]}。逐票取，失败票直接缺（不重试、不造数）。"""
        out: Dict[str, List[Bar]] = {}
        t0 = time.time()
        for i, code in enumerate(codes6, 1):
            bars = self.daily(code, count)
            if bars:
                out[code] = bars
            if every and i % every == 0:
                self._log("eltdx 日线 %d/%d（%.0fs）" % (i, len(codes6), time.time() - t0))
        self._log("eltdx 日线取回 %d/%d 只，%.1fs" % (len(out), len(codes6), time.time() - t0))
        return out

    def profiles(self, codes6: List[str]) -> Dict[str, float]:
        """批量取流通股本快照 {code6: 流通股本(股)}。一次调用拿全市场，实测 5584 只 7.6s。

        口径说明：这是**当前**流通股本，不是历史 PIT——eltdx 不给历史股本序列，
        所以降级口径下 20 日换手率会带一点「用今天股本算昨天换手」的偏差，写进 docs 了。
        """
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
            shares = getattr(row, "circulating_shares", None)
            try:
                v = float(shares) if shares is not None else 0.0
            except (TypeError, ValueError):
                v = 0.0
            if len(code6) == 6 and v > 0:
                out[code6] = v
        return out

    def index_close(self, glb: str = HS300_GLB, count: int = 60
                    ) -> Tuple[Dict[str, float], str]:
        """指数收盘序列 {date8: close}（不复权，指数没有复权概念）。"""
        if not self.available:
            return {}, ""
        try:
            res = self._client.bars.get(glb, period="day", count=int(count))
        except Exception:  # noqa: BLE001
            return {}, ""
        out: Dict[str, float] = {}
        for b in list(getattr(res, "bars", ()) or ()):
            t = getattr(b, "time", None)
            if not hasattr(t, "strftime"):
                continue
            try:
                out[t.strftime("%Y%m%d")] = float(b.close)
            except (TypeError, ValueError):
                continue
        return out, ("eltdx:%s" % glb) if out else ""


def ts_code_of(code6: str) -> str:
    """6 位代码 → '000001.SZ' 形式（与生产版同一映射：6→SH、0/3→SZ、其余→BJ）。"""
    c = code6.zfill(6)
    if c[0] == "6":
        return c + ".SH"
    if c[0] in "03":
        return c + ".SZ"
    return c + ".BJ"
