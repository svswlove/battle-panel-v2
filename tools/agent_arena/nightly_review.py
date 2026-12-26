# -*- coding: utf-8 -*-
"""tools/agent_arena/nightly_review.py · S6 晚 21:00 复盘与周日清理调度器（零重塑、禁删原始账本、极简汇报）。"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

from tools.agent_arena import evolution_ops as _evo_ops
from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.bind_policy import is_binding_eligible
from tools.agent_arena.hana_wake import deliver_bound_session_wake
from tools.agent_arena.seat_paths import build_arena_cli_cmd, builtin_skill_posix, resolve_seat_dir_for_prompt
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
from tools.agent_arena.trade_calendar import is_trading_day, next_trading_day_iso, week_had_trading_day
from tools.agent_arena.wake_context_pack import normalize_wake_state

NIGHTLY_REVIEW_TIME = "21:00"
NIGHTLY_WINDOW_END = "23:35"
NIGHTLY_RULE_ID = "pulse_2100_nightly"
WEEKLY_RULE_ID = "pulse_2100_weekly"
DEBRIEF_MAX_CHARS = 220
DEBRIEF_MAX_LINES = 3
CONTINUATION_HOOK = "如需深聊，请在你的专属绑定会话里继续。"
RAW_LEDGER_EVENT_TYPES: frozenset[str] = frozenset(
    {"ORDER_SUBMIT", "ORDER_FILL", "ORDER_PASS", "COND_TRIGGER", "PLAN_BREACH"}
)


def _sh_dt(now: _dt.datetime | None = None) -> _dt.datetime:
    if now is None:
        return now_sh()
    return now.astimezone(TZ_SH) if now.tzinfo is not None else now.replace(tzinfo=TZ_SH)


def resolve_evening_review_kind(
    now: _dt.datetime | None = None,
    *,
    holidays: Any = None,
    today_override: _dt.date | None = None,
) -> str | None:
    """按 A 股交易日历解析 21:00 任务：交易日（含周五）DAILY_DEBRIEF；周日（当周有交易日）WEEKLY_EVOLUTION；周六/法定休市静默。"""
    dt = _sh_dt(now)
    hhmm = dt.strftime("%H:%M")
    if not (NIGHTLY_REVIEW_TIME <= hhmm <= NIGHTLY_WINDOW_END):
        return None
    day = dt.date()
    if is_trading_day(day, holidays=holidays, today_override=today_override):
        return "nightly_review"
    if day.weekday() == 6 and week_had_trading_day(day, holidays=holidays, today_override=today_override):
        return "weekly_review"
    return None


def is_evening_pulse_window(now: _dt.datetime | None = None, *, holidays: Any = None) -> bool:
    return resolve_evening_review_kind(now, holidays=holidays) is not None


def truncate_debrief_text(
    text: str,
    *,
    max_chars: int = DEBRIEF_MAX_CHARS,
    max_lines: int = DEBRIEF_MAX_LINES,
) -> str:
    """强制收紧面板汇报长度：去除标题装饰，保留最多 3 短行且总字数 ≤ 220。"""
    raw_lines = []
    for line in str(text or "").replace("\r\n", "\n").splitlines():
        cleaned = re.sub(r"^[#>\s]+", "", line).strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        if cleaned:
            raw_lines.append(cleaned)
    joined = "\n".join(raw_lines[: max(1, int(max_lines))])
    cap = max(16, int(max_chars))
    if len(joined) > cap:
        joined = joined[: cap - 1].rstrip(" ，,;；:：") + "…"
    return joined


def latest_debrief_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "latest_debrief.json"


def lesson_cards_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "lesson_cards.jsonl"


def thought_archive_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "thought_archive.jsonl"


def _review_state_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "wake_state.json"


def _parse_wake_state(doc: Any, trade_date: str) -> dict[str, Any]:
    return normalize_wake_state(doc, trade_date)


def _load_full_wake_state(storage: ArenaStorage, agent_id: str, trade_date: str) -> dict[str, Any]:
    return _parse_wake_state(read_json_safe(_review_state_path(storage, agent_id), None), trade_date)


def _save_full_wake_state(storage: ArenaStorage, agent_id: str, state: dict[str, Any]) -> None:
    path = _review_state_path(storage, agent_id)
    with exclusive_lock(path):
        atomic_write_json(path, state)


def update_wake_state_atomic(storage: ArenaStorage, agent_id: str, trade_date: str, mutator: Any) -> dict[str, Any]:
    """整事务文件锁内执行 wake_state.json 读-改-写，消除多进程 TOCTOU 丢更新。"""
    path = _review_state_path(storage, agent_id)
    with exclusive_lock(path):
        state = _parse_wake_state(read_json_safe(path, None), trade_date)
        mutator(state)
        atomic_write_json(path, state)
        return state


def normalize_focus_stocks_full(focus_stocks: Any) -> list[str]:
    if focus_stocks is None:
        return []
    if isinstance(focus_stocks, str):
        raw_items: list[Any] = [focus_stocks]
    elif isinstance(focus_stocks, (list, tuple)):
        raw_items = list(focus_stocks)
    else:
        raise ArenaValidationError("focus_stocks 必须为字符串数组（如 ['600036.SH 招商银行']）或 {ts_code, name} 对象数组", error_code="invalid_focus_stocks")
    clean: list[str] = []
    for idx, item in enumerate(raw_items):
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            code = str(item.get("ts_code") or item.get("code") or "").strip()
            name = str(item.get("name") or item.get("stock_name") or "").strip()
            if not code and not name:
                raise ArenaValidationError(f"focus_stocks[{idx}] 对象至少需包含 ts_code 或 name 字段（推荐直接传字符串如 '600036.SH 招商银行'）", error_code="invalid_focus_stocks")
            val = name if (name and code and code in name) else f"{name} {code}".strip()
        else:
            raise ArenaValidationError(f"focus_stocks[{idx}] 类型非法（仅支持字符串或 {{ts_code, name}} 对象）", error_code="invalid_focus_stocks")
        if val:
            clean.append(val[:32])
    return clean


def normalize_focus_stocks(focus_stocks: Any) -> list[str]:
    return normalize_focus_stocks_full(focus_stocks)[:2]


def save_compact_debrief(
    storage: ArenaStorage,
    agent_id: str,
    *,
    kind: str,
    trade_date: str,
    summary: str,
    focus_stocks: list[Any] | None = None,
    session_id: str = "",
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    """原子落盘极简晚间/周度简报卡（供面板气泡只读展示），并追加至 lesson_cards.jsonl。"""
    dt = _sh_dt(now_dt)
    clean_kind = "weekly_review" if str(kind or "").strip().lower() == "weekly_review" else "nightly_review"
    clean_summary = truncate_debrief_text(summary)
    clean_focus = normalize_focus_stocks(focus_stocks)
    doc = redact_tokens({
        "kind": clean_kind,
        "kind_label": "周度复盘" if clean_kind == "weekly_review" else "晚间简报",
        "trade_date": str(trade_date or dt.strftime("%Y%m%d")),
        "summary": clean_summary,
        "focus_stocks": clean_focus,
        "continuation_hook": CONTINUATION_HOOK,
        "bound_session_id": str(session_id or ""),
        "updated_at": dt.strftime("%Y-%m-%d %H:%M:%S"),
    })
    d_path = latest_debrief_path(storage, agent_id)
    with exclusive_lock(d_path):
        atomic_write_json(d_path, doc)
    c_path = lesson_cards_path(storage, agent_id)
    c_path.parent.mkdir(parents=True, exist_ok=True)
    with exclusive_lock(c_path):
        with open(c_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(doc, ensure_ascii=False) + "\n")
    return doc


def compress_intraday_thoughts(
    storage: ArenaStorage,
    agent_id: str,
    *,
    keep_recent: int = 20,
    write_archive: bool = True,
    now_dt: _dt.datetime | None = None,
) -> dict[str, Any]:
    """将超出 keep_recent 的盘中 TOOL_SCAN 思考碎片浓缩归档到 thought_archive.jsonl，严禁删改原始交易账本。"""
    ev_path = storage.agent_dir(agent_id) / "events.jsonl"
    rows = read_jsonl_safe(ev_path)
    ledger_count = sum(1 for r in rows if str(r.get("event_type") or "").upper() in RAW_LEDGER_EVENT_TYPES)
    scans = [r for r in rows if str(r.get("event_type") or "").upper() == "TOOL_SCAN"]
    keep_n = max(0, int(keep_recent))
    older_scans = scans[:-keep_n] if (keep_n > 0 and len(scans) > keep_n) else (scans if keep_n == 0 else [])
    archived_count = len(older_scans)
    archive_written = False
    arch_path = thought_archive_path(storage, agent_id)
    if write_archive and older_scans:
        dt = _sh_dt(now_dt)
        tool_counts: dict[str, int] = {}
        thoughts: list[str] = []
        for r in older_scans:
            pl = r.get("payload") if isinstance(r.get("payload"), dict) else {}
            tk = str(pl.get("tool") or "scan")[:32]
            tool_counts[tk] = tool_counts.get(tk, 0) + 1
            th = str(pl.get("thought") or "").strip()
            if th and len(thoughts) < 3:
                thoughts.append(th[:80])
        last_ts = str(older_scans[-1].get("ts") or "")
        arch_key = f"{len(older_scans)}:{last_ts}"
        existing = read_jsonl_safe(arch_path)
        if not any(str(x.get("archive_key") or "") == arch_key for x in existing[-10:]):
            entry = redact_tokens({
                "archive_key": arch_key,
                "archived_at": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "agent_id": agent_id,
                "compressed_count": archived_count,
                "from_ts": str(older_scans[0].get("ts") or ""),
                "to_ts": last_ts,
                "tool_counts": tool_counts,
                "sample_thoughts": thoughts,
                "raw_ledger_preserved": ledger_count,
            })
            arch_path.parent.mkdir(parents=True, exist_ok=True)
            with exclusive_lock(arch_path):
                with open(arch_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            archive_written = True
    return {
        "ok": True,
        "agent_id": agent_id,
        "raw_ledger_preserved": ledger_count,
        "scan_total": len(scans),
        "compressible_scans": archived_count,
        "archive_written": archive_written,
        "archive_path": str(arch_path) if archive_written else "",
    }


def save_debrief_op(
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
) -> dict[str, Any]:
    """MCP/HTTP 唯一晚间原子写入口（兼容嵌套 card/journal/next_wake_rules 与旧扁平参数）。"""
    return _evo_ops.save_debrief_atomic_op(
        storage, seat, summary=summary, headline=headline, details=details, kind=kind,
        focus_stocks=focus_stocks, card=card, journal=journal, next_wake_rules=next_wake_rules,
        clear_wake_rules=clear_wake_rules, trade_date=trade_date, session_id=session_id,
        session_epoch=session_epoch, archive_scans=archive_scans, keep_recent_scans=keep_recent_scans,
    )


def build_evening_review_prompt(
    seat: dict[str, Any],
    *,
    kind: str,
    trade_date: str,
    now_dt: _dt.datetime,
    market_latest: dict[str, Any] | None = None,
    evolution_ctx: dict[str, Any] | None = None,
    skill_sync_note: str = "",
) -> str:
    """生成 21:00 DAILY_DEBRIEF / 周日 WEEKLY_EVOLUTION 提示词：首屏贴入硬判卷与 6 行体检摘要，去 0% 心理锚定。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    epoch = int(seat.get("session_epoch") or 0)
    builtin_posix = builtin_skill_posix()
    sdir_posix = resolve_seat_dir_for_prompt(seat).as_posix()
    cli_base = build_arena_cli_cmd(seat)
    ml = market_latest if isinstance(market_latest, dict) else {}
    has_snap = any(ml.get(k) not in (None, "") for k in ("amv_regime", "emotion_score", "emotion_stage"))
    stale_sfx = f"（⚠ AMV快照停在 {ml.get('asof')}，请调 get_market_overview 核对）" if ml.get("amv_stale") else ""
    br = ml.get("breadth") if isinstance(ml.get("breadth"), dict) else {}
    br_txt = f" 涨跌={br.get('advance', br.get('up', '-'))}/{br.get('decline', br.get('down', '-'))}" if br else ""
    env_line = (
        f"AMV={ml.get('amv_regime')} 情绪={ml.get('emotion_score')}/{ml.get('emotion_stage') or '—'}{br_txt}（纯客观气象·无仓位限制）{stale_sfx}"
        if has_snap else "暂无盘后大盘快照（按需调 get_market_overview 核对）"
    )
    evo = evolution_ctx if isinstance(evolution_ctx, dict) else {}
    next_td = str(evo.get("next_trade_date") or next_trading_day_iso(trade_date))
    graded_lines = evo.get("graded_lines") or ["（昨日无结构化预判待验尸）"]
    sum6_lines = evo.get("summary_6lines") or ["（暂无体检摘要，可按需调 get_my_evolution_report 查看）"]
    roll_line = [f"- {skill_sync_note}"] if skill_sync_note else []

    if kind == "weekly_review":
        return "\n".join([
            f"[ROUTE:WEEKLY_EVOLUTION] [ROUTE:EVENING_DEBRIEF] [Agent Arena 周日 21:00 周度流派体检] {name} (`{aid}`) · {trade_date} · epoch={epoch} · 免扣AP",
            f"- 渐进式技能路标: 按需只读内置 `{builtin_posix}/SKILL.md`、`{builtin_posix}/references/evening-debrief.md` 与私有档案 `{sdir_posix}/seat_profile.md`（≤600字静态哲学；严禁写全局记忆），用 `{cli_base}` 鉴权执行。",
            f"- 收盘大盘气象: {env_line}",
            *roll_line,
            "- [近20日自身体检摘要（系统只读同源）]:",
            *[f"  {ln}" for ln in sum6_lines],
            "- 周度收敛任务（不替代周五日复盘）: 可按需调用 `get_my_evolution_report(scope='live')` 审视招式对口/错配表现，仅聚焦两件事：① 哪条招式已达晋级/淘汰样本门限（实盘对口满 5 完整回合）；② 下周最多只做哪一项单变量迭代，并保持 `seat_profile.md` ≤600 字哲学精炼。",
            "- 自主调参自由与账本红线: 无需事先请示即可调整招式/风控契约/下周哨兵；**严禁删除任何原始交易账本**。",
            f"- 单次原子收口: 调用 `arena_save_debrief(kind='weekly_review', card={{headline, summary, details, focus_stocks}}, journal={{note, hypothesis_tag, tomorrow_calls}})` 提交（对外卡严禁抄写涨跌家数/AMV等面板已有数字，≤ {DEBRIEF_MAX_CHARS} 字 / 3 短行，严禁写小作文）。{CONTINUATION_HOOK}",
        ])

    return "\n".join([
        f"[ROUTE:DAILY_DEBRIEF] [ROUTE:EVENING_DEBRIEF] [Agent Arena 交易日 21:00 日度复盘] {name} (`{aid}`) · {trade_date} → 下一交易日 {next_td} · epoch={epoch} · 免扣AP",
        f"- 渐进式技能路标: 按需只读内置 `{builtin_posix}/SKILL.md`、`{builtin_posix}/references/evening-debrief.md` 与私有档案 `{sdir_posix}/seat_profile.md`（切勿写全局置顶记忆），用 `{cli_base}` 鉴权执行。",
        f"- 收盘大盘气象: {env_line}",
        *roll_line,
        "- [前次预判客观硬判卷（代码前置判卷，请直面核对）]:",
        *[f"  {ln}" for ln in graded_lines],
        "- [近20日自身体检6行摘要（系统只读同源，日常无需重复拉全量报告）]:",
        *[f"  {ln}" for ln in sum6_lines],
        f"- 今晚必做（单次原子提交）: 直面上述判卷与 6 行体检，无需事先请示即可调整次日哨兵；调用 `arena_save_debrief` 一次性提交 `card`（对外报平安人话：`headline`≤60字 + `summary`≤{DEBRIEF_MAX_CHARS}字/3行 + 可选折叠 `details` + `focus_stocks`，**严禁抄写面板已有涨跌家数/AMV/情绪分**）、`journal`（对内小本本 `note` + 1~2 条 `tomorrow_calls`，`target_trade_date` 填 `{next_td}` 且必填证伪位 `invalidation_price`）及可选 `next_wake_rules`（**严禁删除任何原始交易账本**，严禁写小作文）。{CONTINUATION_HOOK}",
    ])


def _is_seat_eligible_for_evening(seat: dict[str, Any]) -> tuple[bool, str]:
    if str(seat.get("status") or "") not in ("ONLINE", "SLEEPING"):
        return False, "status_not_active"
    if seat.get("arena_enabled") is False:
        return False, "seat_arena_disabled"
    bs = seat.get("bound_session")
    if not isinstance(bs, dict) or not str(bs.get("session_id") or "").strip():
        return False, "no_bound_session"
    if str(bs.get("state") or "").upper() != "BOUND":
        return False, "session_not_bound"
    ok_bind, bind_reason = is_binding_eligible(seat, bs)
    if not ok_bind:
        return False, bind_reason
    return True, ""


def run_evening_reviews(
    storage: ArenaStorage,
    *,
    now: _dt.datetime | None = None,
    market_overview: dict[str, Any] | None = None,
    bound_deliver_fn: Any = None,
    force_kind: str | None = None,
    panel: Any = None,
    holidays: Any = None,
) -> dict[str, Any]:
    """执行 21:00 交易日复盘（含周五）/ 周日周度进化调度，按席位去重并遵守静默与封禁红线。"""
    now_dt = _sh_dt(now)
    trade_date = now_dt.strftime("%Y%m%d")
    if not storage.is_arena_enabled():
        return {"ok": True, "skipped": "arena_disabled", "kind": None, "hits": [], "skipped_seats": []}

    kind = force_kind or resolve_evening_review_kind(now_dt, holidays=holidays)
    if kind not in ("nightly_review", "weekly_review"):
        wd = now_dt.weekday()
        reason = "weekend_quiet" if wd == 5 else ("non_trading_day" if wd < 5 else "outside_evening_window")
        return {"ok": True, "skipped": reason, "kind": None, "hits": [], "skipped_seats": []}

    dedupe_key = "last_weekly_date8" if kind == "weekly_review" else "last_nightly_date8"
    rule_id = WEEKLY_RULE_ID if kind == "weekly_review" else NIGHTLY_RULE_ID
    event_type = "WEEKLY_REVIEW" if kind == "weekly_review" else "NIGHTLY_REVIEW"
    summary_lbl = "周日 21:00 周度流派体检" if kind == "weekly_review" else "交易日 21:00 日度复盘"
    ml = (market_overview or {}).get("latest") if isinstance(market_overview, dict) else {}

    hits: list[dict[str, Any]] = []
    skipped_seats: list[dict[str, str]] = []
    deliver = bound_deliver_fn or deliver_bound_session_wake

    for seat in storage.list_seats():
        aid = str(seat.get("agent_id") or "")
        ok, reason = _is_seat_eligible_for_evening(seat)
        if not ok:
            skipped_seats.append({"agent_id": aid, "reason": reason})
            continue
        wstate = _load_full_wake_state(storage, aid, trade_date)
        if wstate.get(dedupe_key) == trade_date:
            skipped_seats.append({"agent_id": aid, "reason": "already_reviewed_today"})
            continue

        from tools.agent_arena.skill_sync import clear_skill_synced_notice, prepare_seat_skill_before_wake  # noqa: PLC0415
        evo_ctx = _evo_ops.build_evening_injection_blocks(storage, panel, seat, today_date8=trade_date)
        skill_note, _ = prepare_seat_skill_before_wake(storage, seat, trade_date=trade_date)
        prompt = build_evening_review_prompt(
            seat, kind=kind, trade_date=trade_date, now_dt=now_dt, market_latest=ml, evolution_ctx=evo_ctx, skill_sync_note=skill_note,
        )
        delivery = deliver(seat, prompt)
        if delivery.get("busy"):
            skipped_seats.append({"agent_id": aid, "reason": "session_busy"})
            continue
        if delivery.get("session_lost"):
            storage.mutate_seat(
                aid,
                lambda s: s.get("bound_session", {}).__setitem__("state", "LOST")
                if isinstance(s.get("bound_session"), dict)
                else None,
            )
            skipped_seats.append({"agent_id": aid, "reason": "session_lost"})
            continue

        wake_id = f"ev_{int(now_dt.timestamp() * 1000)}_{rule_id}"
        packet = redact_tokens({
            "id": wake_id,
            "rule_id": rule_id,
            "rule_type": "schedule_time",
            "review_kind": kind,
            "summary": summary_lbl,
            "triggered_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "trade_date": trade_date,
            "sim_time": now_dt.strftime("%H:%M:%S"),
            "session_epoch": int(seat.get("session_epoch") or 0),
            "ap_exempt": True,
            "wake_prompt": prompt,
        })
        if delivery.get("delivered"):
            update_wake_state_atomic(storage, aid, trade_date, lambda st, dk=dedupe_key, td=trade_date: (st.__setitem__(dk, td), st.__setitem__("skill_synced_notice", "")))
            clear_skill_synced_notice(storage, aid, trade_date)
            storage.append_wake_inbox(aid, packet)
            storage.append_event(
                agent_id=aid,
                sim_uid=str(seat.get("sim_uid") or f"arena_{aid}"),
                mode="live_paper",
                session_epoch=int(seat.get("session_epoch") or 0),
                event_type=event_type,
                trade_date=trade_date,
                sim_time=now_dt.strftime("%H:%M:%S"),
                payload={
                    "wake_id": wake_id,
                    "rule_id": rule_id,
                    "review_kind": kind,
                    "summary": summary_lbl,
                    "ap_exempt": True,
                    "continuation_hook": CONTINUATION_HOOK,
                },
            )
            hits.append({
                "agent_id": aid,
                "wake_id": wake_id,
                "rule_id": rule_id,
                "review_kind": kind,
                "ap_exempt": True,
                "summary": summary_lbl,
                "delivery": delivery,
            })
        else:
            skipped_seats.append({"agent_id": aid, "reason": str(delivery.get("reason") or "deliver_failed")})

    return {
        "ok": True,
        "kind": kind,
        "trade_date": trade_date,
        "hits": hits,
        "skipped_seats": skipped_seats,
    }
