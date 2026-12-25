# -*- coding: utf-8 -*-
"""tools/agent_arena/evolution_ops.py · 原子晚间落盘、私有小本本、自动策略变更日志与体检摘要桥接。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

from app.shared.arena_call_grader import TomorrowCallValidationError, format_graded_calls_for_prompt, grade_due_calls, validate_tomorrow_calls
from app.shared.arena_evolution_math import (
    build_position_episodes,
    compute_playbook_regime_stats,
    format_evening_6line_summary,
)
from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.bind_policy import is_binding_eligible
from tools.agent_arena.storage import (
    ArenaStorage,
    TZ_SH,
    atomic_write_json,
    exclusive_lock,
    now_sh,
    read_json_safe,
    read_jsonl_safe,
    redact_tokens,
)
from tools.agent_arena.style_profiles import validate_style_wake_rules
from tools.agent_arena.trade_calendar import next_trading_day_iso
from tools.agent_arena.validators import validate_wake_rules
from tools.agent_arena.wake_context_pack import inspect_session_rollover

DEBRIEF_MAX_CHARS = 220
DEBRIEF_MAX_LINES = 3
HEADLINE_MAX_CHARS = 60
CONTINUATION_HOOK = "如需深聊，请在你的专属绑定会话里继续。"


def journal_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "journal.jsonl"


def changelog_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "strategy_changelog.jsonl"


def playbooks_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "playbooks.json"


def append_strategy_changelog(
    storage: ArenaStorage,
    agent_id: str,
    *,
    target: str,
    before: Any,
    after: Any,
    reason: str = "",
    source: str = "gateway",
    emergency_reset: bool = False,
    samples_since_last_change: int | None = None,
    version: int | None = None,
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any] | None:
    """网关侧自动拦截 before/after diff 追加写入 strategy_changelog.jsonl（无变化时不落脏条目）。"""
    if before == after:
        return None
    dt = (now_dt.astimezone(TZ_SH) if (now_dt and now_dt.tzinfo) else (now_dt.replace(tzinfo=TZ_SH) if now_dt else now_sh()))
    entry = redact_tokens({
        "ts": dt.strftime("%Y-%m-%d %H:%M:%S"),
        "trade_date": dt.strftime("%Y%m%d"),
        "agent_id": agent_id,
        "target": str(target or "unknown")[:64],
        "source": str(source or "gateway")[:48],
        "version": version,
        "emergency_reset": bool(emergency_reset),
        "samples_since_last_change": samples_since_last_change,
        "reason": str(reason or "")[:240],
        "before": before,
        "after": after,
    })
    p = changelog_path(storage, agent_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(p):
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _clean_headline(raw: Any, fallback_summary: str) -> str:
    txt = re.sub(r"\s+", " ", re.sub(r"^[#>\s]+", "", str(raw or ""))).strip()
    if not txt:
        first = next((ln.strip() for ln in str(fallback_summary or "").splitlines() if ln.strip()), "")
        txt = re.sub(r"^[#>\s]+", "", first).strip()
    if len(txt) > HEADLINE_MAX_CHARS:
        txt = txt[: HEADLINE_MAX_CHARS - 1].rstrip(" ，,;；:：") + "…"
    return txt


def _load_playbook_version(storage: ArenaStorage, agent_id: str) -> int:
    doc = read_json_safe(playbooks_path(storage, agent_id), None)
    if isinstance(doc, dict):
        return int(doc.get("schema_revision") or doc.get("version") or 0)
    return 0


def save_debrief_atomic_op(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    summary: str = "",
    headline: str = "",
    details: str = "",
    kind: str = "nightly_review",
    focus_stocks: list[Any] | None = None,
    card: dict[str, Any] | None = None,
    journal: dict[str, Any] | None = None,
    next_wake_rules: list[dict[str, Any]] | None = None,
    clear_wake_rules: bool = False,
    trade_date: str = "",
    session_id: str = "",
    session_epoch: int | None = None,
    archive_scans: bool | None = None,
    keep_recent_scans: int = 20,
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    """晚间唯一必选原子写接口：校验全量入参后事务化拆写 card + mood.diary + journal + 可选 wake_rules。"""
    from tools.agent_arena.nightly_review import (  # noqa: PLC0415
        compress_intraday_thoughts,
        latest_debrief_path,
        lesson_cards_path,
        normalize_focus_stocks_full,
        truncate_debrief_text,
    )

    if session_epoch is not None:
        cur_ep = int(seat.get("session_epoch") or 0)
        try:
            req_ep = int(session_epoch)
        except (TypeError, ValueError):
            raise ArenaValidationError(f"非法 session_epoch={session_epoch!r}（须为正整数）", error_code="invalid_session_epoch") from None
        if cur_ep > 0 and req_ep != cur_ep:
            err_code = "epoch_invalid" if req_ep > cur_ep else "stale_session_epoch"
            raise ArenaError(
                f"session_epoch={req_ep} 与当前有效代次不符（当前 session_epoch={cur_ep}，请直接改用 session_epoch={cur_ep} 重试，无需重新调用 arena_resume）",
                status_code=409, error_code=err_code,
                details={"expected_epoch": cur_ep, "current_epoch": cur_ep, "received_epoch": req_ep, "fix_hint": f"请改用 session_epoch={cur_ep} 重试（无需重新 resume）。"},
            )
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    ok_bind, bind_reason = is_binding_eligible(seat, bs)
    if not ok_bind and (bind_reason.startswith("blocked_hana_agent") or bind_reason == "binding_unverified"):
        raise ArenaError(f"绑定会话未通过专属会话授权（{bind_reason}），拒绝写入复盘简报", status_code=403, error_code=bind_reason)

    # 1. 兼容嵌套 card 与旧扁平入参，前置全量校验（任一失败零落盘）
    field_errors: list[dict[str, str]] = []
    err_code_first = ""
    c_obj = card if isinstance(card, dict) else {}
    if card is not None and not isinstance(card, dict):
        field_errors.append({"field": "card", "issue": "card 必须为 JSON 对象 {headline, summary, details, focus_stocks}"})
        err_code_first = err_code_first or "invalid_card"
    raw_headline = str(c_obj.get("headline") if c_obj.get("headline") is not None else headline or "").strip()
    raw_summary = str(c_obj.get("summary") if c_obj.get("summary") is not None else summary or "").strip()
    raw_details = str(c_obj.get("details") if c_obj.get("details") is not None else details or "").strip()[:1200]
    raw_focus = c_obj.get("focus_stocks") if "focus_stocks" in c_obj else focus_stocks
    if not raw_summary and raw_headline:
        raw_summary = raw_headline
    if not raw_summary:
        field_errors.append({"field": "card.summary", "issue": "card.summary 或 summary 不能为空（请填写 ≤220 字 / ≤3 短行复盘结论）"})
        err_code_first = err_code_first or "empty_debrief_summary"
    full_focus = normalize_focus_stocks_full(raw_focus)

    dt = (now_dt.astimezone(TZ_SH) if (now_dt and now_dt.tzinfo) else (now_dt.replace(tzinfo=TZ_SH) if now_dt else now_sh()))
    eff_td = str(trade_date or dt.strftime("%Y%m%d")).replace("-", "")[:8]
    def_next_iso = next_trading_day_iso(eff_td)

    clean_journal: dict[str, Any] | None = None
    if journal is not None:
        if not isinstance(journal, dict):
            field_errors.append({"field": "journal", "issue": "journal 必须为 JSON 对象 {note, hypothesis_tag, tomorrow_calls}"})
            err_code_first = err_code_first or "invalid_journal"
        else:
            j_note = str(journal.get("note") or "").strip()
            validated_calls: list[dict[str, Any]] = []
            try:
                validated_calls = validate_tomorrow_calls(journal.get("tomorrow_calls"), default_target_date=def_next_iso)
            except TomorrowCallValidationError as exc:
                field_errors.extend(exc.field_errors)
                err_code_first = err_code_first or "invalid_tomorrow_calls"
            except ValueError as exc:
                field_errors.append({"field": "journal.tomorrow_calls", "issue": str(exc)})
                err_code_first = err_code_first or "invalid_tomorrow_calls"
            if not j_note and not validated_calls and not any(e["field"].startswith("journal.tomorrow_calls") for e in field_errors):
                field_errors.append({"field": "journal", "issue": "journal 至少需填写 note 或 tomorrow_calls 之一"})
                err_code_first = err_code_first or "empty_journal"
            if not field_errors:
                clean_journal = redact_tokens({
                    "ts": dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "trade_date": eff_td,
                    "kind": "weekly_review" if str(kind or "").strip().lower() == "weekly_review" else "nightly_review",
                    "hypothesis_tag": str(journal.get("hypothesis_tag") or "").strip()[:40],
                    "note": j_note[:4000],
                    "tomorrow_calls": validated_calls,
                })

    # 防踩坑：next_wake_rules 省略或传 []（未显式 clear_wake_rules=True）时保留原哨兵，避免误清空
    wake_action = "unchanged"
    cleaned_rules: list[dict[str, Any]] | None = None
    wake_notes: list[str] = []
    if next_wake_rules is not None:
        if not isinstance(next_wake_rules, list):
            field_errors.append({"field": "next_wake_rules", "issue": "next_wake_rules 必须为规则数组"})
            err_code_first = err_code_first or "invalid_wake_rules"
        elif len(next_wake_rules) > 0:
            try:
                cleaned_rules, wake_notes = validate_style_wake_rules(seat.get("style_profile"), validate_wake_rules(next_wake_rules))
                wake_action = "replaced"
            except ArenaValidationError as exc:
                field_errors.append({"field": "next_wake_rules", "issue": str(exc)})
                err_code_first = err_code_first or "invalid_wake_rules"
        elif clear_wake_rules:
            cleaned_rules = []
            wake_action = "cleared"
        else:
            wake_action = "unchanged_empty_list"

    if field_errors:
        msg = "；".join(f"{e['field']}: {e['issue']}" for e in field_errors)
        raise ArenaValidationError(msg, error_code=err_code_first or "validation_error", details={"field_errors": field_errors})

    # 2. 校验全部通过，开始落盘
    aid = str(seat.get("agent_id") or "")
    eff_sid = str(session_id or bs.get("session_id") or "")
    clean_kind = "weekly_review" if str(kind or "").strip().lower() == "weekly_review" else "nightly_review"
    clean_sum = truncate_debrief_text(raw_summary)
    clean_hl = _clean_headline(raw_headline, clean_sum)
    pb_ver = _load_playbook_version(storage, aid)

    doc = redact_tokens({
        "kind": clean_kind,
        "kind_label": "周度复盘" if clean_kind == "weekly_review" else "晚间简报",
        "trade_date": eff_td,
        "headline": clean_hl,
        "summary": clean_sum,
        "details": raw_details,
        "playbook_version": pb_ver if pb_ver > 0 else None,
        "focus_stocks": full_focus[:2],
        "continuation_hook": CONTINUATION_HOOK,
        "bound_session_id": eff_sid,
        "updated_at": dt.strftime("%Y-%m-%d %H:%M:%S"),
    })
    d_path = latest_debrief_path(storage, aid)
    with exclusive_lock(d_path):
        atomic_write_json(d_path, doc)
    c_path = lesson_cards_path(storage, aid)
    c_path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(c_path):
        with open(c_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(doc, ensure_ascii=False) + "\n")

    # 同步刷新 soul_capsule.mood.diary（严禁触碰主人 top_gems / top_mistakes）
    with contextlib.suppress(Exception):
        cap = storage.load_soul_capsule(aid)
        mood = dict(cap.get("mood") or {}) if isinstance(cap.get("mood"), dict) else {}
        mood["diary"] = clean_hl
        mood["updated_at"] = dt.strftime("%Y-%m-%d %H:%M:%S")
        cap["mood"] = mood
        storage.save_soul_capsule(aid, cap)

    if clean_journal is not None:
        jp = journal_path(storage, aid)
        jp.parent.mkdir(parents=True, exist_ok=True)
        with exclusive_lock(jp):
            with open(jp, "a", encoding="utf-8") as f:
                f.write(json.dumps(clean_journal, ensure_ascii=False) + "\n")

    wake_saved: dict[str, Any] | None = None
    if cleaned_rules is not None:
        old_rules = list(storage.load_wake_rules(aid).get("rules") or [])
        wake_saved = storage.save_wake_rules(aid, cleaned_rules)
        append_strategy_changelog(
            storage, aid, target="wake_rules", before=old_rules, after=wake_saved["rules"],
            reason=f"晚间复盘原子更新({clean_kind})", source="arena_save_debrief", now_dt=dt,
        )

    do_archive = (clean_kind == "weekly_review") if archive_scans is None else bool(archive_scans)
    arch = compress_intraday_thoughts(storage, aid, keep_recent=keep_recent_scans, write_archive=True) if do_archive else None
    out: dict[str, Any] = {
        "ok": True,
        "agent_id": aid,
        "debrief": doc,
        "journal_saved": clean_journal is not None,
        "tomorrow_calls_count": len(clean_journal.get("tomorrow_calls") or []) if clean_journal else 0,
        "wake_rules_action": wake_action,
        "wake_rule_count": len(wake_saved["rules"]) if wake_saved else None,
        "wake_style_notes": wake_notes,
        "archive": arch,
    }
    if len(full_focus) > 2:
        out["focus_stocks_truncated"], out["focus_stocks_dropped"] = True, full_focus[2:]
    if (roll := inspect_session_rollover(seat)).get("needs_rollover"):
        out["context_rollover"] = roll
    return out


def get_my_evolution_report_op(
    storage: ArenaStorage,
    panel: Any,
    seat: dict[str, Any],
    *,
    scope: str = "live",
    window_days: int = 20,
    today_date: str = "",
) -> dict[str, Any]:
    """只读免扣 AP 体检报告：优先走面板同源路由，离线/测试时平滑回退本地账本聚合。"""
    aid = str(seat.get("agent_id") or "")
    clean_scope = scope if scope in ("live", "campaign", "all") else "live"
    win = max(5, min(120, int(window_days or 20)))
    if panel is not None and hasattr(panel, "get_seat_evolution"):
        with contextlib.suppress(Exception):
            res = panel.get_seat_evolution(aid, scope=clean_scope, window_days=win, today_date=today_date)
            if isinstance(res, dict) and res.get("ok"):
                return res

    # 本地离线兜底（确保单测与网关降级模式也能产出同口径 6 行摘要与判卷）
    sim_dir = storage.base_dir.parent / "sim" / "universes" / str(seat.get("sim_uid") or f"arena_{aid}")
    execs = read_jsonl_safe(sim_dir / "executions.jsonl")
    decs = read_jsonl_safe(sim_dir / "decisions.jsonl")
    pb_doc = read_json_safe(playbooks_path(storage, aid), {})
    pbs = pb_doc.get("playbooks") if isinstance(pb_doc, dict) and isinstance(pb_doc.get("playbooks"), list) else []
    ov_doc = read_json_safe(storage.agent_dir(aid) / "playbook_tag_overrides.json", None)
    tag_ovs = [x for x in (ov_doc.get("overrides") or []) if isinstance(x, dict)] if isinstance(ov_doc, dict) else []
    stop_doc = read_json_safe(storage.agent_dir(aid) / "position_plan_overrides.json", None)
    stop_ovs = dict(stop_doc.get("positions") or {}) if isinstance(stop_doc, dict) and isinstance(stop_doc.get("positions"), dict) else {}
    j_rows = read_jsonl_safe(journal_path(storage, aid))
    eps = build_position_episodes(execs, decs, registered_playbooks=pbs, tag_overrides=tag_ovs, stop_overrides=stop_ovs)
    pb_stats = compute_playbook_regime_stats(eps, pbs)
    td8 = str(today_date or now_sh().strftime("%Y%m%d")).replace("-", "")[:8]
    day_orders = [d for d in decs if isinstance(d, dict) and str(d.get("trade_date") or "").replace("-", "")[:8] == td8]
    day_execs = [e for e in execs if isinstance(e, dict) and str(e.get("trade_date") or "").replace("-", "")[:8] == td8]
    graded = grade_due_calls(j_rows, today_date8=td8, bars_by_code={}, day_orders=day_orders, day_executions=day_execs)
    report: dict[str, Any] = {
        "ok": True, "agent_id": aid, "scope": clean_scope, "window_days": win, "as_of_date": td8,
        "today_macro_regime": "CHOPPY", "episode_count": len(eps), "playbooks": pb_stats,
        "regime_benchmark_alpha": {"window_days": 0, "by_regime": {}, "flags": []},
        "pass_audit": {"pass_count": 0, "good_pass_count": 0, "missed_edge_count": 0},
        "micro_diagnostics": {"excursion_causes": {}, "unfilled_limit": {}, "planned_vs_impulse": {}},
        "anti_gaming": {"untagged_rate_pct": 0.0},
        "graded_tomorrow_calls": graded,
        "source": "local_fallback",
    }
    report["summary_6lines"] = format_evening_6line_summary(report)
    return report


def build_evening_injection_blocks(
    storage: ArenaStorage,
    panel: Any,
    seat: dict[str, Any],
    *,
    today_date8: str,
) -> dict[str, Any]:
    """为 21:00 晚间复盘 Prompt 装配：①昨日预判硬判卷 ②6行体检摘要 ③下一交易日指针。"""
    rep = get_my_evolution_report_op(storage, panel, seat, scope="live", window_days=20, today_date=today_date8)
    graded = rep.get("graded_tomorrow_calls") if isinstance(rep.get("graded_tomorrow_calls"), list) else []
    summary_6 = rep.get("summary_6lines") if isinstance(rep.get("summary_6lines"), list) else format_evening_6line_summary(rep)
    return {
        "next_trade_date": next_trading_day_iso(today_date8),
        "graded_calls": graded,
        "graded_lines": format_graded_calls_for_prompt(graded),
        "summary_6lines": summary_6,
        "report": rep,
    }
