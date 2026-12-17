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
    "pct_change",
    "volume_spike",
    "sector_move",
    "schedule_time",
)

_F10_CLAIM_RE = re.compile(
    r"(?i)(\bROE\b|\bPE\b|\bPB\b|\bPS\b|\bPEG\b|\bEPS\b|\bF10\b|"
    r"市盈率|市净率|净利率|毛利率|净利润|营收同比|业绩预告|财务指标|基本面估值|股东户数|北向持股)"
)
_NEWS_CLAIM_RE = re.compile(r"(公告|快讯|中标|减持计划|业绩快报|突发消息|利好消息)")
_CHIPS_CLAIM_RE = re.compile(r"(筹码峰|获利盘|套牢盘|筹码集中)")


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
    stop_loss_1r: float | None,
    horizon: str,
    qty: int | None = None,
    position_pct: float | None = None,
    order_type: str = "limit",
    price: float | None = None,
    rejected_candidates: list[dict[str, Any]] | None = None,
    max_slippage_pct: float | None = None,
    allow_stale_limit: bool = False,
    quote: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """白盒下单硬校验：必填字段 + 止损方向 + 淘汰股 + 行情新鲜度守门 + 滑点保护。"""
    ts = normalize_ts_code(ts_code)
    if not ts:
        raise ArenaValidationError(f"非法证券代码: {ts_code!r}", error_code="invalid_ts_code")
    side_u = str(side or "").strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ArenaValidationError(f"非法方向 side: {side!r}（仅允许 BUY / SELL）", error_code="invalid_side")
    otype = str(order_type or "limit").strip().lower()
    if otype not in ("limit", "market"):
        raise ArenaValidationError(f"非法委托方式 order_type: {order_type!r}（仅允许 limit / market）")
    if (qty is None or int(qty) <= 0) and (position_pct is None or float(position_pct) <= 0):
        raise ArenaValidationError("qty 与 position_pct 必须至少提供一个正值", error_code="invalid_qty")
    thesis_s = str(thesis or "").strip()
    if len(thesis_s) < 8:
        raise ArenaValidationError("白盒铁律：thesis（交易逻辑）不能为空且至少 8 字", error_code="missing_thesis")
    horizon_s = str(horizon or "").strip()
    if not horizon_s:
        raise ArenaValidationError("白盒铁律：horizon（预期持仓周期）不能为空", error_code="missing_horizon")
    if stop_loss_1r is None or float(stop_loss_1r) <= 0:
        raise ArenaValidationError("白盒铁律：stop_loss_1r（事前 1R 止损价）必须为正数", error_code="missing_stop_loss_1r")
    sl_val = round(float(stop_loss_1r), 4)

    norm_rej = validate_rejected_candidates(
        rejected_candidates,
        target_ts_code=ts,
        required=(side_u == "BUY"),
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
            )
        if not allow_stale_limit:
            raise ArenaValidationError(
                f"STALE_QUOTE_REJECTED: {ts} 当前行情 fresh=False，默认拒单（如确需休市联调限价挂单，请显式传 allow_stale_limit=true）。",
                error_code="STALE_QUOTE_REJECTED",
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

    ref_px = eff_price or last_px
    if side_u == "BUY" and ref_px is not None and sl_val >= ref_px:
        raise ArenaValidationError(
            f"买单 1R 止损价 ({sl_val}) 必须严格低于参考买入价 ({ref_px})",
            error_code="invalid_stop_loss_1r",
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
) -> dict[str, Any]:
    """论据指纹校验：核对白盒论据是否与本回合实际 tool_call_trace 匹配，抓幻觉标 HALLUCINATED_REASON。"""
    ts = normalize_ts_code(ts_code)
    text_all = " ".join([str(thesis or ""), *(str(r.get("reason") or "") for r in (rejected_candidates or []))])
    inspected_code = False
    viewed_f10 = False
    viewed_news = False
    viewed_chips = False
    for rec in trace_records:
        codes = rec.get("ts_codes") or []
        secs = set(rec.get("sections") or [])
        tool = str(rec.get("tool") or "")
        if ts and ts in codes:
            if tool in ("get_stock_brief", "compare_stocks"):
                inspected_code = True
            if "f10" in secs:
                viewed_f10 = True
            if "chips" in secs:
                viewed_chips = True
            if "news" in secs:
                viewed_news = True
        if tool == "get_news_brief":
            viewed_news = True

    flags: list[str] = []
    details: list[str] = []
    if str(side).upper() == "BUY" and ts and not inspected_code:
        flags.append("HALLUCINATED_REASON")
        details.append(f"未先调用 get_stock_brief/compare_stocks 侦查 {ts} 即发起买入")
    if _F10_CLAIM_RE.search(text_all) and not viewed_f10:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用 ROE/PE/PB/财务/F10 指标，但本回合未查该标的 F10（或受流派屏蔽）")
    if _NEWS_CLAIM_RE.search(text_all) and not viewed_news:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用公告/快讯/消息面，但本回合未查该标的快讯")
    if _CHIPS_CLAIM_RE.search(text_all) and not viewed_chips:
        if "HALLUCINATED_REASON" not in flags:
            flags.append("HALLUCINATED_REASON")
        details.append("论据引用筹码峰/获利盘，但本回合未查筹码分布")

    return {
        "hallucinated": bool(flags),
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
        if rtype in ("price_above", "price_below", "pct_change", "volume_spike") and not ts:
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
        cleaned.append(row)
    return cleaned
