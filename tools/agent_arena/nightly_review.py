# -*- coding: utf-8 -*-
"""tools/agent_arena/nightly_review.py · S6 晚 21:00 复盘与周日清理调度器（零重塑、禁删原始账本、极简汇报）。"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any

from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.bind_policy import is_binding_eligible
from tools.agent_arena.hana_wake import deliver_bound_session_wake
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


def resolve_evening_review_kind(now: _dt.datetime | None = None) -> str | None:
    """按北京时间解析 21:00 晚间任务类型：周一至周四 nightly_review，周五/周六静默跳过，周日 weekly_review。"""
    dt = _sh_dt(now)
    hhmm = dt.strftime("%H:%M")
    if not (NIGHTLY_REVIEW_TIME <= hhmm <= NIGHTLY_WINDOW_END):
        return None
    wd = dt.weekday()  # 0=Mon .. 4=Fri, 5=Sat, 6=Sun
    if wd in (0, 1, 2, 3):
        return "nightly_review"
    if wd == 6:
        return "weekly_review"
    return None


def is_evening_pulse_window(now: _dt.datetime | None = None) -> bool:
    return resolve_evening_review_kind(now) is not None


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
    if not isinstance(doc, dict):
        return {"trade_date": trade_date, "fired": {}, "last_nightly_date8": "", "last_weekly_date8": ""}
    same_day = str(doc.get("trade_date") or "") == trade_date
    return {
        "trade_date": trade_date,
        "fired": dict(doc.get("fired") or {}) if same_day else {},
        "last_nightly_date8": str(doc.get("last_nightly_date8") or ""),
        "last_weekly_date8": str(doc.get("last_weekly_date8") or ""),
    }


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
    summary: str,
    kind: str = "nightly_review",
    focus_stocks: list[Any] | None = None,
    trade_date: str = "",
    session_id: str = "",
    session_epoch: int | None = None,
    archive_scans: bool | None = None,
    keep_recent_scans: int = 20,
) -> dict[str, Any]:
    """MCP/HTTP 工具入口：校验绑定会话授权与非空摘要后落盘极简简报卡，可选归档盘中扫描碎片。"""
    if session_epoch is not None:
        cur_ep = int(seat.get("session_epoch") or 0)
        try:
            req_ep = int(session_epoch)
        except (TypeError, ValueError):
            raise ArenaValidationError(f"非法 session_epoch={session_epoch!r}（须为正整数）", error_code="invalid_session_epoch") from None
        if cur_ep > 0 and req_ep != cur_ep:
            raise ArenaError(
                f"session_epoch={req_ep} 已过期（当前有效 session_epoch={cur_ep}，请先调用 arena_resume 获取最新代次或省略该可选参数）",
                status_code=409, error_code="stale_session_epoch", details={"expected_epoch": cur_ep, "received_epoch": req_ep},
            )
    bs = seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {}
    ok_bind, bind_reason = is_binding_eligible(seat, bs)
    if not ok_bind and (bind_reason.startswith("blocked_hana_agent") or bind_reason == "binding_unverified"):
        raise ArenaError(f"绑定会话未通过专属会话授权（{bind_reason}），拒绝写入复盘简报", status_code=403, error_code=bind_reason)
    clean_sum = str(summary or "").strip()
    if not clean_sum:
        raise ArenaValidationError("summary 不能为空（请填写 2–3 短行复盘结论）", error_code="empty_debrief_summary")
    full_focus = normalize_focus_stocks_full(focus_stocks)
    aid = str(seat.get("agent_id") or "")
    eff_sid = str(session_id or bs.get("session_id") or "")
    clean_kind = "weekly_review" if str(kind or "").strip().lower() == "weekly_review" else "nightly_review"
    doc = save_compact_debrief(
        storage, aid, kind=clean_kind, trade_date=trade_date, summary=clean_sum,
        focus_stocks=full_focus[:2], session_id=eff_sid,
    )
    do_archive = (clean_kind == "weekly_review") if archive_scans is None else bool(archive_scans)
    arch = compress_intraday_thoughts(storage, aid, keep_recent=keep_recent_scans, write_archive=True) if do_archive else None
    out: dict[str, Any] = {"ok": True, "agent_id": aid, "debrief": doc, "archive": arch}
    if len(full_focus) > 2:
        out["focus_stocks_truncated"], out["focus_stocks_dropped"] = True, full_focus[2:]
    return out


def build_evening_review_prompt(
    seat: dict[str, Any],
    *,
    kind: str,
    trade_date: str,
    now_dt: _dt.datetime,
    market_latest: dict[str, Any] | None = None,
) -> str:
    """生成 21:00 晚间复盘 / 周日清理提示词：自主调参免审批、禁删账本、面板汇报 ≤ 3 短行。"""
    aid = str(seat.get("agent_id") or "")
    name = str(seat.get("name") or aid)
    epoch = int(seat.get("session_epoch") or 0)
    skill_dir = str(seat.get("skill_dir") or f".agents/skills/agent-arena-{aid}").strip()
    ml = market_latest if isinstance(market_latest, dict) else {}
    has_snap = any(ml.get(k) not in (None, "") for k in ("amv_regime", "trend_baseline_ref_pct", "position_cap_pct", "emotion_score"))
    stale_sfx = f"（⚠ AMV快照停在 {ml.get('asof')}，请调 get_market_overview 核对最新收盘/实时口径）" if ml.get("amv_stale") else ""
    ref_pct = ml.get("trend_baseline_ref_pct", ml.get("position_cap_pct"))
    env_line = (
        f"AMV={ml.get('amv_regime')} 情绪={ml.get('emotion_score')} 右侧趋势参考={ref_pct}%（客观气象·非仓限）{stale_sfx}"
        if has_snap else "暂无盘后大盘快照（请先调 get_market_overview 获取最新数据）"
    )

    if kind == "weekly_review":
        return "\n".join([
            f"[ROUTE:EVENING_DEBRIEF] [Agent Arena 周日 21:00 周度总结与清理] {name} (`{aid}`) · {trade_date} · epoch={epoch} · 免扣AP",
            f"- 渐进式技能路标: 按需读取 `{skill_dir}/SKILL.md`、`{skill_dir}/references/evening-debrief.md` 与 `{skill_dir}/seat_profile.md`（切勿写全局置顶记忆），用 `scripts/arena_client.py` 鉴权执行。",
            f"- 大盘气象(客观遥测): {env_line}",
            f"- 本周收尾任务: 回顾本周自定 1R 纪律执行与收益表现，调用 `arena_save_debrief`（传 `kind='weekly_review'`, `summary`, `focus_stocks`）归档思考碎片并保存极简周报（**严禁删除任何原始交易账本**）。",
            "- 流派进化与防墙头草原则: 对照 `seat_profile.md` 中的核心赚钱假说（Edge Hypothesis），严格区分「本流派盈亏同源的正常 1R 试错磨损」与「假说本身证伪」；拒绝因 1~2 笔止损就推翻流派左右摇摆，也拒绝消极躺平——累计满 5~8 笔同逻辑样本或走完一轮情绪周期后再迭代流派章程与 `risk_contract`。",
            "- 自主调参自由: 这是模拟盘游乐场，你可**无需事先请示**直接调整下周策略/风控契约/观察池/哨兵规则，然后简短汇报你改了什么。",
            f"- 面板汇报铁律（严禁写小作文）: 仅输出 2–3 短行（总字数 ≤ {DEBRIEF_MAX_CHARS} 字）：本周结论与改动 + 下周 1–2 个重点关注方向/触发点。{CONTINUATION_HOOK}",
        ])

    return "\n".join([
        f"[ROUTE:EVENING_DEBRIEF] [Agent Arena 晚 21:00 复盘与次日计划] {name} (`{aid}`) · {trade_date} · epoch={epoch} · 免扣AP",
        f"- 渐进式技能路标: 按需读取 `{skill_dir}/SKILL.md`、`{skill_dir}/references/evening-debrief.md` 与 `{skill_dir}/seat_profile.md`（切勿写全局置顶记忆），用 `scripts/arena_client.py` 鉴权执行。",
        f"- 大盘气象(客观遥测): {env_line}",
        "- 今晚任务: 阅读盘后大盘快照与快讯/公告，复盘当日得失并拟定明日计划，完成后调用 `arena_save_debrief`（传 `kind='nightly_review'`, `summary`, `focus_stocks=['代码 名称']`）提交简报卡（**严禁删除任何原始交易账本**）。",
        "- 流派定力与进化指引: 请用 `seat_profile.md` 中你自己的核心赚钱假说审视今日得失——区分「本流派正常的 1R 试错成本」与「核心假说失效」，切勿因单笔合规止损就轻易叛变流派或消极永久空仓；建议累计 5~8 笔同逻辑样本或一轮情绪周期后再切换流派章程。",
        "- 自主调参自由: 这是模拟盘游乐场，你可**无需事先请示**直接微调策略/风控契约/观察池/哨兵/计划，事后把改动简要告诉主人即可。",
        f"- 面板汇报铁律（严禁写小作文）: 仅输出 2–3 短行（总字数 ≤ {DEBRIEF_MAX_CHARS} 字）：今日改动 + 明日 1–2 个关注标的/触发点。{CONTINUATION_HOOK}",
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
) -> dict[str, Any]:
    """执行 21:00 晚间复盘/周日清理调度，严格按席位按日去重并遵守静默与封禁红线。"""
    now_dt = _sh_dt(now)
    trade_date = now_dt.strftime("%Y%m%d")
    if not storage.is_arena_enabled():
        return {"ok": True, "skipped": "arena_disabled", "kind": None, "hits": [], "skipped_seats": []}

    kind = force_kind or resolve_evening_review_kind(now_dt)
    if kind not in ("nightly_review", "weekly_review"):
        wd = now_dt.weekday()
        reason = "weekend_quiet" if wd in (4, 5) else "outside_evening_window"
        return {"ok": True, "skipped": reason, "kind": None, "hits": [], "skipped_seats": []}

    dedupe_key = "last_weekly_date8" if kind == "weekly_review" else "last_nightly_date8"
    rule_id = WEEKLY_RULE_ID if kind == "weekly_review" else NIGHTLY_RULE_ID
    event_type = "WEEKLY_REVIEW" if kind == "weekly_review" else "NIGHTLY_REVIEW"
    summary_lbl = "周日 21:00 周度总结与清理" if kind == "weekly_review" else "晚 21:00 复盘与次日计划"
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

        prompt = build_evening_review_prompt(
            seat, kind=kind, trade_date=trade_date, now_dt=now_dt, market_latest=ml,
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
            update_wake_state_atomic(storage, aid, trade_date, lambda st, dk=dedupe_key, td=trade_date: st.__setitem__(dk, td))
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
