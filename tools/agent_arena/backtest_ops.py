# -*- coding: utf-8 -*-
"""tools/agent_arena/backtest_ops.py · 只读防穿越历史回测 K 线批量拉取工具（get_backtest_bars）。"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any

from tools.agent_arena import blind_mask as _bm, replay_ops as _replay_ops
from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.panel_client import PanelClient, normalize_time_series, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, today8
from tools.agent_arena.validators import ToolTraceRecorder

VALID_BACKTEST_PERIODS: tuple[str, ...] = ("d", "w", "m", "1m", "5d_1m")
MAX_BACKTEST_CODES = 20
MAX_BACKTEST_BARS = 500


def _norm_d8(raw: Any) -> str:
    s = re.sub(r"\D", "", str(raw or "").strip())
    if len(s) >= 8:
        return s[:8]
    return ""


def _next_day8(d8: str) -> str:
    try:
        dt = _dt.datetime.strptime(d8, "%Y%m%d").date() + _dt.timedelta(days=1)
        return dt.strftime("%Y%m%d")
    except ValueError:
        return d8


def _bar_d8(row: dict[str, Any]) -> str:
    for k in ("trade_date", "date", "rq", "time_label", "t", "time"):
        val = row.get(k)
        if val not in (None, ""):
            d = _norm_d8(val)
            if len(d) == 8:
                return d
    return ""


def _point_hms(row: dict[str, Any]) -> str:
    raw = str(row.get("t") or row.get("time") or "").strip()
    m = re.search(r"(\d{2}:\d{2}(?::\d{2})?)", raw)
    if not m:
        return ""
    s = m.group(1)
    return f"{s}:00" if len(s) == 5 else s


def get_backtest_bars_op(
    storage: ArenaStorage,
    panel: PanelClient,
    tracer: ToolTraceRecorder,
    seat: dict[str, Any],
    *,
    ts_codes: list[str],
    end_date: str = "",
    period: str = "d",
    limit: int = 120,
    adjust: str = "qfq",
    replay_uid: str | None = None,
) -> dict[str, Any]:
    """只读拉取严格截止于 end_date 的历史 K 线，零未来数据泄露、零生产库写锁。"""
    if not isinstance(ts_codes, list) or not (1 <= len(ts_codes) <= MAX_BACKTEST_CODES):
        raise ArenaValidationError(
            f"get_backtest_bars 需要传入 1~{MAX_BACKTEST_CODES} 只证券代码列表 ts_codes",
            error_code="invalid_ts_codes",
            details={"fix_hint": "例如传 ts_codes=['600036.SH', '000001.SZ'], end_date='20261218', period='d', limit=120"},
        )
    per = str(period or "d").strip().lower()
    if per not in VALID_BACKTEST_PERIODS:
        raise ArenaValidationError(
            f"不支持的 period={period!r}（仅允许 {VALID_BACKTEST_PERIODS}）",
            error_code="invalid_period",
            details={"fix_hint": f"日线传 'd'、周线传 'w'、月线传 'm'、单日分时传 '1m'、五日分时传 '5d_1m'。"},
        )
    lim = max(1, min(MAX_BACKTEST_BARS, int(limit or 120)))
    adj_raw = str(adjust or "qfq").strip().lower()
    if adj_raw not in ("qfq", ""):
        raise ArenaValidationError("价格统一使用前复权，adjust 仅支持 'qfq'", error_code="invalid_adjust")
    adj = "qfq"

    _, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid)
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)

    req_d8 = ""
    if end_date:
        if blind_spec and str(end_date).strip().upper().startswith("DAY-"):
            rev_dates = {v: k for k, v in ((blind_spec.get("date_to_alias") or {}).items())}
            req_d8 = _norm_d8(rev_dates.get(str(end_date).strip(), ""))
        else:
            req_d8 = _norm_d8(end_date)
        if len(req_d8) != 8:
            raise ArenaValidationError(
                f"非法 end_date={end_date!r}（请传 YYYYMMDD 或 YYYY-MM-DD）",
                error_code="invalid_end_date",
                details={"fix_hint": "请传入 8 位截止交易日，如 end_date='20261218'。"},
            )
    camp_d8 = _norm_d8(camp.get("trade_date")) if isinstance(camp, dict) else ""
    camp_hms = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
    eff_end_d8 = req_d8 or camp_d8 or today8()
    clamped_by_replay = False
    if camp_d8 and eff_end_d8 > camp_d8:
        eff_end_d8 = camp_d8
        clamped_by_replay = True

    norm_codes: list[str] = []
    for raw_c in ts_codes:
        resolved = _bm.resolve_input_code(blind_spec, raw_c) if blind_spec else raw_c
        nc = normalize_ts_code(resolved)
        if not nc:
            raise ArenaValidationError(
                f"非法证券代码: {raw_c!r}",
                error_code="invalid_ts_code",
                details={"fix_hint": "请传 6 位 A 股代码或带交易所后缀代码，如 '600519.SH' 或 '300750.SZ'。"},
            )
        if nc not in norm_codes:
            norm_codes.append(nc)

    series_by_code: dict[str, dict[str, Any]] = {}
    before_excl = _next_day8(eff_end_d8)

    for code in norm_codes:
        out_key = _bm.register_code(blind_spec, code) if isinstance(blind_spec, dict) else code
        if per in ("d", "w", "m"):
            raw_bars: list[dict[str, Any]] = []
            if per == "d":
                doc = panel._get_optional(
                    f"/api/p/kline/bars/{code}",
                    params={"limit": min(MAX_BACKTEST_BARS, max(lim + 60, 250)), "adjust": adj or "qfq"},
                    use_cache=True,
                    sim_session=sim_session,
                )
                if isinstance(doc.get("bars"), list):
                    raw_bars = [b for b in doc["bars"] if isinstance(b, dict)]
            # 若为周/月线，或日线窗口早于最近缓存尾部，则走 /api/kline?before= 定点拉取
            oldest_d8 = min((_bar_d8(b) for b in raw_bars if _bar_d8(b)), default="")
            if per in ("w", "m") or not raw_bars or (oldest_d8 and oldest_d8 > eff_end_d8):
                kdoc = panel._get_optional(
                    f"/api/kline/{code}",
                    params={"period": per, "limit": lim, "before": before_excl, "include_mf": 0},
                    use_cache=True,
                    sim_session=sim_session,
                )
                if isinstance(kdoc.get("bars"), list) and kdoc["bars"]:
                    raw_bars = [b for b in kdoc["bars"] if isinstance(b, dict)]
            pit_bars = [b for b in raw_bars if (not _bar_d8(b)) or _bar_d8(b) <= eff_end_d8]
            series_by_code[out_key] = normalize_time_series(pit_bars, limit=lim)
        elif per == "1m":
            idoc = panel._get_optional(
                f"/api/intraday/{code}",
                params={"date": eff_end_d8},
                use_cache=True,
                sim_session=sim_session,
            )
            doc_d8 = _norm_d8(idoc.get("date")) or eff_end_d8
            pts = []
            for p in (idoc.get("points") or []):
                if isinstance(p, dict):
                    row = dict(p)
                    if "p" in row and "price" not in row:
                        row["price"] = row.pop("p")
                    pts.append(row)
            if doc_d8 > eff_end_d8:
                pts = []
            elif camp_d8 and eff_end_d8 == camp_d8 and camp_hms:
                pts = [p for p in pts if (not _point_hms(p)) or _point_hms(p) <= camp_hms]
            series_by_code[out_key] = {
                "date": doc_d8 if doc_d8 <= eff_end_d8 else eff_end_d8,
                "prev_close": idoc.get("prev_close"),
                **normalize_time_series(pts, time_keys=("t", "time"), limit=lim),
            }
        else:  # 5d_1m
            mdoc = panel._get_optional(
                f"/api/intraday_multi/{code}",
                params={"days": 5, "end": eff_end_d8},
                use_cache=True,
                sim_session=sim_session,
            )
            pts_raw = [p for p in (mdoc.get("points") or mdoc.get("bars") or []) if isinstance(p, dict)]
            pit_pts = []
            for p in pts_raw:
                pd8 = _bar_d8(p)
                if pd8 and pd8 > eff_end_d8:
                    continue
                if camp_d8 and pd8 == camp_d8 and camp_hms and _point_hms(p) > camp_hms:
                    continue
                row = dict(p)
                if "p" in row and "price" not in row:
                    row["price"] = row.pop("p")
                pit_pts.append(row)
            series_by_code[out_key] = normalize_time_series(pit_pts, time_keys=("date", "t", "time"), limit=lim)

    tracer.record(seat["agent_id"], seat["session_epoch"], tool="get_backtest_bars", ts_codes=norm_codes, sections=["bars", "backtest"])
    actual_dates = [_norm_d8((s.get("latest") or {}).get("date") or (s.get("latest") or {}).get("trade_date") or (s.get("latest") or {}).get("time_label") or s.get("date")) for s in series_by_code.values() if isinstance(s, dict)]
    actual_end_d8 = max((d for d in actual_dates if len(d) == 8 and d.isdigit()), default="")
    out = {
        "ok": True,
        "mode": mode,
        "period": per,
        "adjust": adj,
        "requested_end_date": req_d8 or eff_end_d8,
        "effective_end_date": actual_end_d8 or eff_end_d8,
        "clamped_by_replay": clamped_by_replay,
        "pit_guarantee": f"所有返回 K 线严格满足 trade_date <= {eff_end_d8}，按旧→新升序排列，零未来数据泄露。",
        "count": len(norm_codes),
        "series": series_by_code,
    }
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, out)
