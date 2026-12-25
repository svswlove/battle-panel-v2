# -*- coding: utf-8 -*-
"""tools/agent_arena/validators.py · 白盒交易强校验、tool_call_trace 录制与论据指纹防幻觉。"""
from __future__ import annotations

import copy
import re
import threading
from typing import Any

from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.panel_client import normalize_ts_code
from tools.agent_arena.storage import now_str

VALID_WAKE_RULE_TYPES: tuple[str, ...] = (
    "price_above",
    "price_below",
    "auction_price_above",
    "auction_price_below",
    "pct_change",
    "volume_spike",
    "sector_move",
    "schedule_time",
)

_F10_CLAIM_RE = re.compile(
    r"(?i)((?<![A-Za-z0-9_])(?:ROE|PE|PB|PEG|EPS|F10|PS(?!\s*[:：]))(?![A-Za-z0-9_])|"
    r"市盈率|市净率|净利率|毛利率|净利润|营收同比|业绩预告|财务指标|基本面估值|股东户数|北向持股)"
)
_NEWS_CLAIM_RE = re.compile(r"(公告|快讯|中标|减持计划|业绩快报|突发消息|利好消息)")
_CHIPS_CLAIM_RE = re.compile(r"(筹码峰|获利盘|套牢盘|筹码集中)")
_EXTERNAL_RESEARCH_RE = re.compile(r"(回测|脚本|量化|自研|模型信号|师父|私下复盘|本地指标)")
VALID_EXTERNAL_EVIDENCE_SOURCES: frozenset[str] = frozenset({"external", "backtest", "script", "coaching", "local"})
VALID_ATTACH_SECTIONS: frozenset[str] = frozenset({"news", "chips", "f10"})
MAX_ATTACH_CODES = 3


class ToolTraceRecorder:
    """按 (agent_id, session_epoch) 录制只读情报工具调用轨迹，供下单时做论据指纹核验。"""

    def __init__(self, *, max_per_session: int = 80) -> None:
        self.max_per_session = max(10, int(max_per_session))
        self._lock = threading.Lock()
        self._traces: dict[tuple[str, int], list[dict[str, Any]]] = {}

    def record(
        self,
        agent_id: str,
        session_epoch: int,
        *,
        tool: str,
        ts_codes: list[str] | None = None,
        sections: list[str] | None = None,
    ) -> dict[str, Any]:
        entry = {
            "ts": now_str(),
            "tool": str(tool),
            "ts_codes": [normalize_ts_code(c) for c in (ts_codes or []) if normalize_ts_code(c)],
            "sections": [str(s) for s in (sections or []) if str(s).strip()],
        }
        key = (str(agent_id), int(session_epoch))
        with self._lock:
            buf = self._traces.setdefault(key, [])
            if entry["tool"] == "replay_inline_pulse":
                prev = next((r for r in buf if r.get("tool") == "replay_inline_pulse"), None)
                if prev is not None:
                    prev["ts"] = entry["ts"]
                    prev["ts_codes"] = list(dict.fromkeys([*(prev.get("ts_codes") or []), *entry["ts_codes"]]))
                    prev["sections"] = list(dict.fromkeys([*(prev.get("sections") or []), *entry["sections"]]))
                    return copy.deepcopy(prev)
            buf.append(entry)
            if len(buf) > self.max_per_session:
                self._traces[key] = buf[-self.max_per_session:]
        return copy.deepcopy(entry)

    def snapshot(self, agent_id: str, session_epoch: int) -> list[dict[str, Any]]:
        key = (str(agent_id), int(session_epoch))
        with self._lock:
            return copy.deepcopy(self._traces.get(key, []))

    def clear_session(self, agent_id: str, session_epoch: int) -> None:
        with self._lock:
            self._traces.pop((str(agent_id), int(session_epoch)), None)


def validate_rejected_candidates(
    rejected_candidates: list[dict[str, Any]] | None,
    *,
    target_ts_code: str = "",
    required: bool = False,
) -> list[dict[str, Any]]:
    items = list(rejected_candidates or [])
    if required and len(items) < 1:
        raise ArenaValidationError(
            "买单必须填写 rejected_candidates（至少 1 只同期淘汰备选股及淘汰理由）。",
            error_code="missing_rejected_candidates",
        )
    norm_out: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            raise ArenaValidationError(f"rejected_candidates[{idx}] 必须是对象 {{ts_code, reason}}")
        rc = normalize_ts_code(str(item.get("ts_code") or item.get("code") or ""))
        if not rc:
            raise ArenaValidationError(f"rejected_candidates[{idx}] 缺少合法 ts_code")
        if target_ts_code and rc == target_ts_code:
            raise ArenaValidationError(f"淘汰股 {rc} 不能与当前买入标的相同")
        reason = str(item.get("reason") or "").strip()
        if len(reason) < 4:
            raise ArenaValidationError(f"rejected_candidates[{idx}] ({rc}) 缺少有效淘汰理由（至少 4 字）")
        norm_out.append({"ts_code": rc, "reason": reason})
    return norm_out


def validate_place_order(
    *,
    ts_code: str,
    side: str,
    thesis: str,
    stop_loss_1r: float | None = None,
    horizon: str,
    qty: int | None = None,
    position_pct: float | None = None,
    order_type: str | None = None,
    price: float | None = None,
    rejected_candidates: list[dict[str, Any]] | None = None,
    require_rejected_candidates: bool = False,
    max_slippage_pct: float | None = None,
    allow_stale_limit: bool = False,
    quote: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """白盒下单硬校验：必填字段 + 整手股数 + 止损方向 + 可选淘汰股 + 行情新鲜度守门 + 滑点保护。"""
    ts = normalize_ts_code(ts_code)
    if not ts:
        raise ArenaValidationError(
            f"非法证券代码: {ts_code!r}",
            error_code="invalid_ts_code",
            details={"fix_hint": "请传 6 位 A 股代码或带后缀代码，如 '600519.SH'、'000001.SZ'、'300750.SZ'。"},
        )
    side_u = str(side or "").strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ArenaValidationError(
            f"非法方向 side: {side!r}（仅允许 BUY / SELL）",
            error_code="invalid_side",
            details={"fix_hint": "买入请传 side='BUY'，卖出请传 side='SELL'。"},
        )
    raw_ot = str(order_type or "").strip().lower()
    has_pos_price = False
    if price is not None:
        try:
            px_num = float(price)
        except (TypeError, ValueError):
            raise ArenaValidationError(
                f"非法委托价 price={price!r}：必须为大于 0 的数字",
                error_code="INVALID_PRICE",
                details={"fix_hint": "限价单请传入大于 0 的 price；市价单请省略 price 或传 order_type='market'。"},
            ) from None
        if px_num <= 0:
            raise ArenaValidationError(
                f"INVALID_PRICE: 限价单必须指定正委托价（收到 price={price!r}）",
                error_code="INVALID_PRICE",
                details={"fix_hint": "委托价 price 必须大于 0；若想按现价即时撮合请去掉 price 并传 order_type='market'（或省略 order_type）。"},
            )
        has_pos_price = True
    otype = raw_ot or ("limit" if has_pos_price else "market")
    if otype not in ("limit", "market"):
        raise ArenaValidationError(
            f"非法委托方式 order_type: {order_type!r}（仅允许 limit / market）",
            details={"fix_hint": "限价单传 order_type='limit' 并配 price，市价单传 order_type='market'（或省略 order_type 自动按是否带正 price 推断）。"},
        )
    if position_pct is not None:
        pct_v = float(position_pct)
        if pct_v <= 0.0 or pct_v > 1.0:
            raise ArenaValidationError(
                f"position_pct={position_pct!r} 越界：必须传入 (0, 1] 小数比例（如 20% 仓位请传 0.2，勿传百分比 20）",
                error_code="invalid_position_pct",
                details={"fix_hint": f"请将 position_pct 改为 0~1 小数，例如 {round(min(1.0, max(0.05, pct_v / 100.0)), 2) if pct_v > 1 else 0.2}。"},
            )
    if (qty is None or int(qty) <= 0) and (position_pct is None or float(position_pct) <= 0):
        raise ArenaValidationError(
            "qty 与 position_pct 必须至少提供一个正值",
            error_code="invalid_qty",
            details={"fix_hint": "按固定股数买请传 qty=100（100的整数倍），按比例买请传 position_pct=0.2。"},
        )
    if side_u == "BUY" and qty is not None and (int(qty) <= 0 or int(qty) % 100 != 0):
        near_lot = max(100, (int(qty) // 100) * 100)
        raise ArenaValidationError(
            f"A股买入股数 qty={qty} 非法：买单必须是 100 股（1 手）的正整数倍",
            error_code="odd_lot_buy_rejected",
            details={"fix_hint": f"请将买入 qty 调整为 100 的正整数倍，例如 qty={near_lot}。"},
        )
    thesis_s = str(thesis or "").strip()
    if len(thesis_s) < 8:
        raise ArenaValidationError(
            "白盒铁律：thesis（交易逻辑）不能为空且至少 8 字",
            error_code="missing_thesis",
            details={"fix_hint": "请用至少 8 个字简明记录本次买卖的真实依据（回测信号、量价承接或离场理由均可）。"},
        )
    horizon_s = str(horizon or "").strip()
    if not horizon_s:
        raise ArenaValidationError(
            "白盒铁律：horizon（预期持仓周期）不能为空",
            error_code="missing_horizon",
            details={"fix_hint": "请传入预期周期，如 '1-3d'、'5d'、'2w' 或卖出时传 'exit'。"},
        )
    sl_val: float | None = None
    if side_u == "BUY":
        if stop_loss_1r is None or float(stop_loss_1r) <= 0:
            raise ArenaValidationError(
                "白盒铁律：stop_loss_1r（事前 1R 止损价）必须为正数",
                error_code="missing_stop_loss_1r",
                details={"fix_hint": "买入请传严格低于买入价的事前 1R 逻辑失效位（会在 K 线同图画出止损虚线）。"},
            )
        sl_val = round(float(stop_loss_1r), 4)
    elif stop_loss_1r is not None and float(stop_loss_1r) > 0:
        sl_val = round(float(stop_loss_1r), 4)

    norm_rej = validate_rejected_candidates(
        rejected_candidates,
        target_ts_code=ts,
        required=(side_u == "BUY" and bool(require_rejected_candidates)),
    )

    q = quote if isinstance(quote, dict) else {}
    last_px = float(q["last"]) if q.get("last") not in (None, "") and float(q["last"]) > 0 else None
    lim_up = float(q["limit_up"]) if q.get("limit_up") not in (None, "") and float(q["limit_up"]) > 0 else None
    lim_dn = float(q["limit_down"]) if q.get("limit_down") not in (None, "") and float(q["limit_down"]) > 0 else None
    fresh_val = q.get("fresh")
    warnings: list[str] = []

    # 边界 2：行情新鲜度守门
    if fresh_val is False:
        if otype == "market":
            raise ArenaValidationError(
                f"STALE_QUOTE_REJECTED: {ts} 当前行情 fresh=False（休市或日线回退），严禁提交市价单。",
                error_code="STALE_QUOTE_REJECTED",
                details={"fix_hint": "休市时段请改用限价单 order_type='limit', price=..., allow_stale_limit=True，或等待连续竞价开盘。"},
            )
        if not allow_stale_limit:
            raise ArenaValidationError(
                f"STALE_QUOTE_REJECTED: {ts} 当前行情 fresh=False，默认拒单（如确需休市联调限价挂单，请显式传 allow_stale_limit=true）。",
                error_code="STALE_QUOTE_REJECTED",
                details={"fix_hint": "若需在休市/盘前预埋限价挂单，请显式加上 allow_stale_limit=True。"},
            )
        warnings.append("STALE_QUOTE_WARNING")

    eff_price = float(price) if (price is not None and float(price) > 0) else None
    eff_otype = otype

    # 滑点保护 max_slippage_pct
    if max_slippage_pct is not None:
        ms = float(max_slippage_pct)
        if ms <= 0 or ms > 20.0:
            raise ArenaValidationError("max_slippage_pct 必须在 (0, 20] 区间内")
        if last_px is not None:
            if eff_otype == "market" or eff_price is None:
                bound = last_px * (1.0 + ms / 100.0) if side_u == "BUY" else last_px * (1.0 - ms / 100.0)
                if lim_up is not None:
                    bound = min(bound, lim_up)
                if lim_dn is not None:
                    bound = max(bound, lim_dn)
                eff_otype = "limit"
                eff_price = round(bound, 2)
            else:
                adverse_pct = (
                    (eff_price / last_px - 1.0) * 100.0
                    if side_u == "BUY"
                    else (1.0 - eff_price / last_px) * 100.0
                )
                if adverse_pct > ms + 1e-6:
                    raise ArenaValidationError(
                        f"SLIPPAGE_EXCEEDED: 委托价 {eff_price} 相对现价 {last_px} 不利偏离 {adverse_pct:.2f}% > max_slippage_pct={ms:.2f}%",
                        error_code="SLIPPAGE_EXCEEDED",
                    )

    if eff_otype == "limit" and eff_price is None:
        raise ArenaValidationError(
            "INVALID_PRICE: 限价单必须指定正委托价（price > 0）。",
            error_code="INVALID_PRICE",
            details={"fix_hint": "显式传 order_type='limit' 时必须提供大于 0 的 price；若想按市价即时撮合请传 order_type='market' 或省略 order_type。"},
        )
    if eff_otype == "limit" and eff_price is not None:
        if lim_up is not None and eff_price > lim_up + 1e-6:
            raise ArenaValidationError(f"PRICE_OUT_OF_LIMIT: 限价 {eff_price} 超过涨停价 {lim_up}。", error_code="PRICE_OUT_OF_LIMIT", details={"price": eff_price, "limit_up": lim_up, "limit_down": lim_dn, "fix_hint": f"请将委托价调整至 [{lim_dn or 0}, {lim_up}] 涨跌停区间内。"})
        if lim_dn is not None and eff_price < lim_dn - 1e-6:
            raise ArenaValidationError(f"PRICE_OUT_OF_LIMIT: 限价 {eff_price} 低于跌停价 {lim_dn}。", error_code="PRICE_OUT_OF_LIMIT", details={"price": eff_price, "limit_up": lim_up, "limit_down": lim_dn, "fix_hint": f"请将委托价调整至 [{lim_dn}, {lim_up or ''}] 涨跌停区间内。"})
    ref_px = eff_price or last_px
    if side_u == "BUY" and sl_val is not None and ref_px is not None and sl_val >= ref_px:
        raise ArenaValidationError(
            f"买单 1R 止损价 ({sl_val}) 必须严格低于参考买入价 ({ref_px})",
            error_code="invalid_stop_loss_1r",
            details={"fix_hint": f"请将 stop_loss_1r 设为低于 {ref_px} 的逻辑失效价位（如 {round(ref_px * 0.96, 2)}）。"},
        )

    return {
        "ts_code": ts,
        "side": side_u,
        "order_type": eff_otype,
        "price": eff_price,
        "qty": int(qty) if qty is not None else None,
        "position_pct": float(position_pct) if position_pct is not None else None,
        "thesis": thesis_s,
        "stop_loss_1r": sl_val,
        "horizon": horizon_s,
        "rejected_candidates": norm_rej,
        "warnings": warnings,
    }


def check_evidence_fingerprint(
    *,
    thesis: str,
    rejected_candidates: list[dict[str, Any]],
    trace_records: list[dict[str, Any]],
    ts_code: str,
    side: str,
    allow_external_evidence: bool = False,
    evidence_source: str = "",
    inline_pushed: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """论据指纹校验：盲测态严抓幻觉；非盲测态允许显式声明外部回测/伴生脚本/私下研究来源。"""
    ts = normalize_ts_code(ts_code)
    text_all = " ".join([str(thesis or ""), *(str(r.get("reason") or "") for r in (rejected_candidates or []))])
    ev_src = str(evidence_source or "").strip().lower()
    if allow_external_evidence and (ev_src in VALID_EXTERNAL_EVIDENCE_SOURCES or _EXTERNAL_RESEARCH_RE.search(text_all)):
        return {
            "hallucinated": False,
            "flags": [],
            "details": ["非盲测态命中外部回测/伴生脚本/私下研究来源，豁免网关内工具轨迹强校验"],
            "evidence_source": ev_src or "external_inferred",
            "tool_call_trace": trace_records[-15:],
        }
    inspected_code = False
    code_secs: dict[str, set[str]] = {}
    all_secs: set[str] = set()
    global_news = False
    if isinstance(inline_pushed, dict):
        for p_c, raw_ps in inline_pushed.items():
            nc = normalize_ts_code(p_c)
            if not nc:
                continue
            ps = {str(s).lower() for s in (raw_ps or [])}
            code_secs.setdefault(nc, set()).update(ps)
            all_secs.update(ps)
            if nc == ts:
                inspected_code = True
    for rec in trace_records:
        codes = [normalize_ts_code(c) for c in (rec.get("ts_codes") or []) if normalize_ts_code(c)]
        secs = {str(s).lower() for s in (rec.get("sections") or [])}
        tool = str(rec.get("tool") or "")
        for c_item in codes:
            code_secs.setdefault(c_item, set()).update(secs)
            all_secs.update(secs)
            if c_item == ts and tool in ("get_stock_brief", "compare_stocks", "get_backtest_bars", "wake_inline_push", "replay_inline_pulse"):
                inspected_code = True
        if tool == "get_news_brief":
            global_news = True

    t_secs = code_secs.get(ts, set())
    viewed_f10, viewed_chips, viewed_news = ("f10" in t_secs), ("chips" in t_secs), ("news" in t_secs or global_news)

    flags: list[str] = []
    details: list[str] = []
    unscouted = False
    if str(side).upper() == "BUY" and ts and not inspected_code:
        if allow_external_evidence:
            unscouted = True
            details.append(f"未使用本机侦查工具查询 {ts}（可能依赖外部信息源/主人清单，仅留痕不记幻觉）")
        else:
            flags.append("HALLUCINATED_REASON")
            details.append(f"未先调用 get_stock_brief/compare_stocks 侦查 {ts} 即发起买入")

    thesis_s = str(thesis or "")
    rej_pairs = [
        (str(r.get("reason") or ""), code_secs.get(rc, set()) if (rc := normalize_ts_code(str(r.get("ts_code") or r.get("code") or ""))) else all_secs)
        for r in (rejected_candidates or []) if isinstance(r, dict)
    ]
    f10_miss = (_F10_CLAIM_RE.search(thesis_s) and not viewed_f10) or any(_F10_CLAIM_RE.search(txt) and "f10" not in rs for txt, rs in rej_pairs)
    news_miss = (_NEWS_CLAIM_RE.search(thesis_s) and not viewed_news) or any(_NEWS_CLAIM_RE.search(txt) and not ("news" in rs or global_news) for txt, rs in rej_pairs)
    chips_miss = (_CHIPS_CLAIM_RE.search(thesis_s) and not viewed_chips) or any(_CHIPS_CLAIM_RE.search(txt) and "chips" not in rs for txt, rs in rej_pairs)
    if f10_miss:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用 ROE/PE/PB/财务/F10 指标，但本回合未查对应标的 F10（或受流派屏蔽）")
    if news_miss:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用公告/快讯/消息面，但本回合未查对应标的快讯")
    if chips_miss:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用筹码峰/获利盘，但本回合未查对应标的筹码分布")

    return {
        "hallucinated": bool(flags),
        "unscouted_symbol": unscouted,
        "flags": flags,
        "details": details,
        "tool_call_trace": trace_records[-15:],
    }


def validate_pass_args(
    *,
    reason: str,
    ts_code: str = "",
    rejected_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    reason_s = str(reason or "").strip()
    if len(reason_s) < 6:
        raise ArenaValidationError("record_pass 必须填写空仓/放弃理由（至少 6 字）", error_code="missing_pass_reason")
    ts = normalize_ts_code(ts_code) if str(ts_code or "").strip() else ""
    rej = validate_rejected_candidates(rejected_candidates, target_ts_code="", required=False)
    return {"reason": reason_s, "ts_code": ts, "rejected_candidates": rej}


def validate_wake_rules(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(rules, list):
        raise ArenaValidationError("rules 必须是列表")
    if len(rules) > 20:
        raise ArenaValidationError("单席位最多配置 20 条盘中唤醒哨兵规则")
    cleaned: list[dict[str, Any]] = []
    for idx, r in enumerate(rules):
        if not isinstance(r, dict):
            raise ArenaValidationError(f"rules[{idx}] 必须是对象")
        rtype = str(r.get("type") or "").strip().lower()
        if rtype not in VALID_WAKE_RULE_TYPES:
            raise ArenaValidationError(f"rules[{idx}] 非法 type={rtype!r}（允许 {VALID_WAKE_RULE_TYPES}）")
        rid = str(r.get("rule_id") or f"rule_{idx + 1}").strip()
        ts = normalize_ts_code(str(r.get("ts_code") or "")) if r.get("ts_code") else ""
        if rtype in ("price_above", "price_below", "auction_price_above", "auction_price_below", "pct_change", "volume_spike") and not ts:
            raise ArenaValidationError(f"rules[{idx}] ({rtype}) 必须指定合法 ts_code")
        if rtype == "schedule_time" and not str(r.get("at") or "").strip():
            raise ArenaValidationError(f"rules[{idx}] (schedule_time) 必须指定 at（如 '14:40'）")
        row: dict[str, Any] = {
            "rule_id": rid,
            "type": rtype,
            "ts_code": ts,
            "sector_code": str(r.get("sector_code") or "").strip(),
            "threshold": r.get("threshold"),
            "at": str(r.get("at") or "").strip(),
            "note": str(r.get("note") or "").strip(),
            "enabled": bool(r.get("enabled", True)),
        }
        if r.get("side") not in (None, ""):
            row["side"] = str(r.get("side")).strip().upper()
        if r.get("cooldown_min") not in (None, ""):
            try:
                cd_val = float(r.get("cooldown_min"))
                if cd_val >= 0:
                    row["cooldown_min"] = int(cd_val) if cd_val.is_integer() else round(cd_val, 2)
            except (TypeError, ValueError):
                raise ArenaValidationError(f"rules[{idx}] cooldown_min 必须为非负数字") from None
        if r.get("attach_codes") is not None:
            raw_ac = r.get("attach_codes")
            if not isinstance(raw_ac, list):
                raise ArenaValidationError(f"rules[{idx}] attach_codes 必须是代码列表（最多 {MAX_ATTACH_CODES} 只）")
            if len(raw_ac) > MAX_ATTACH_CODES:
                raise ArenaValidationError(f"rules[{idx}] attach_codes 最多允许 {MAX_ATTACH_CODES} 只关联标的")
            norm_ac: list[str] = []
            for ac in raw_ac:
                nc = normalize_ts_code(str(ac or ""))
                if not nc:
                    raise ArenaValidationError(f"rules[{idx}] attach_codes 含非法代码: {ac!r}")
                if nc not in norm_ac:
                    norm_ac.append(nc)
            if norm_ac:
                row["attach_codes"] = norm_ac
        if r.get("attach_sections") is not None:
            raw_as = r.get("attach_sections")
            if not isinstance(raw_as, list):
                raise ArenaValidationError(f"rules[{idx}] attach_sections 必须是列表")
            norm_as: list[str] = []
            for s in raw_as:
                sc = str(s or "").strip().lower()
                if sc not in VALID_ATTACH_SECTIONS:
                    raise ArenaValidationError(f"rules[{idx}] 非法 attach_sections={sc!r}（可选 {sorted(VALID_ATTACH_SECTIONS)}）")
                if sc not in norm_as:
                    norm_as.append(sc)
            if norm_as:
                row["attach_sections"] = norm_as
        if r.get("one_shot"):
            row["one_shot"] = True
        if "adjust_for_corp_action" in r and r.get("adjust_for_corp_action") is not None:
            row["adjust_for_corp_action"] = bool(r.get("adjust_for_corp_action"))
        cleaned.append(row)
    return cleaned
