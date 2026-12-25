# -*- coding: utf-8 -*-
"""tools/agent_arena/playbook_ops.py · 招式库 SSOT 状态机、双轨晋级、硬锁重置阀与多宠生态位分化。"""
from __future__ import annotations

import copy
import datetime as _dt
import re
from typing import Any

from app.shared.arena_evolution_math import MACRO_REGIMES, build_position_episodes, compute_playbook_regime_stats, norm_d8
from tools.agent_arena import evolution_ops as _evo_ops
from tools.agent_arena.auth import ArenaError, ArenaValidationError
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_sh, now_str, read_json_safe, read_jsonl_safe, redact_tokens
from tools.agent_arena.style_profiles import evaluate_min_lot_rounding, validate_stop_loss_1r_floor

PLAYBOOK_STATUSES: tuple[str, ...] = ("DRAFT", "INCUBATING", "ACTIVE", "RETIRED")
BASE_FORMAL_SLOT_LIMIT = 2
UNLOCKED_FORMAL_SLOT_LIMIT = 3
CAMPAIGN_UNLOCK_MIN_EPISODES = 8
LIVE_ACTIVE_MIN_EPISODES = 5
CORE_RULE_FIELDS: tuple[str, ...] = ("target_regimes", "entry_rule", "exit_rule", "default_risk_r")
_PB_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,31}$")

SENSORY_LENSES: tuple[dict[str, str], ...] = (
    {
        "id": "mainline_high_turnover",
        "label": "主线连板高换手透镜",
        "focus": "优先盯主线题材前排连板与换手承接，识别分歧转一致与卡位信号",
        "utility_bias": "high_rr_asymmetric",
        "utility_label": "低胜率高盈亏比型（接受合理试错磨损，追求主升大赔率）",
    },
    {
        "id": "trend_pullback",
        "label": "趋势回踩乖离透镜",
        "focus": "优先盯中期多头趋势股缩量回踩均线与低乖离承接，追求低回撤复利",
        "utility_bias": "high_winrate_tight_dd",
        "utility_label": "高胜率窄回撤型（宁可少做不做，严控单笔回撤与胜率质量）",
    },
    {
        "id": "ice_resilient_first_board",
        "label": "冰点抗跌首板透镜",
        "focus": "优先盯大盘逆风/冰点期的逆势抗跌与首板弱转强先手，捕捉情绪拐点",
        "utility_bias": "counter_cycle_inflection",
        "utility_label": "逆周期拐点型（逆风精做先手试错，顺风不盲目追高接力）",
    },
)


def assign_pet_niche_profile(agent_id: str, existing_seats: list[dict[str, Any]] | None = None) -> dict[str, str]:
    """为多只宠物分配差异化感官透镜与胜率-赔率效用偏置，防止同底座模型趋同。"""
    used: dict[str, int] = {x["id"]: 0 for x in SENSORY_LENSES}
    for s in (existing_seats or []):
        if not isinstance(s, dict) or str(s.get("agent_id") or "") == agent_id:
            continue
        lid = str((s.get("niche_profile") or {}).get("id") or "")
        if lid in used:
            used[lid] += 1
    min_cnt = min(used.values())
    cands = [x for x in SENSORY_LENSES if used[x["id"]] == min_cnt]
    idx = sum(ord(ch) for ch in str(agent_id or "pet")) % len(cands)
    return copy.deepcopy(cands[idx])


def load_playbooks_doc(storage: ArenaStorage, agent_id: str) -> dict[str, Any]:
    path = _evo_ops.playbooks_path(storage, agent_id)
    doc = read_json_safe(path, None)
    if not isinstance(doc, dict) or not isinstance(doc.get("playbooks"), list):
        return {"schema_version": 1, "schema_revision": 0, "agent_id": agent_id, "updated_at": "", "playbooks": []}
    return copy.deepcopy(doc)


def count_active_live_playbooks(storage: ArenaStorage, agent_id: str) -> int:
    doc = load_playbooks_doc(storage, agent_id)
    return sum(
        1 for p in doc["playbooks"]
        if isinstance(p, dict) and str(p.get("status") or "").upper() == "ACTIVE" and str(p.get("playbook_id") or "").upper() != "EXPLORE"
    )


def _slot_limit_for(playbooks: list[dict[str, Any]]) -> int:
    has_active = any(isinstance(p, dict) and str(p.get("status") or "").upper() == "ACTIVE" for p in playbooks)
    return UNLOCKED_FORMAL_SLOT_LIMIT if has_active else BASE_FORMAL_SLOT_LIMIT


def _formal_in_use(playbooks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        p for p in playbooks
        if isinstance(p, dict)
        and str(p.get("status") or "").upper() in ("DRAFT", "INCUBATING", "ACTIVE")
        and str(p.get("playbook_id") or "").upper() != "EXPLORE"
    ]


def _normalize_target_regimes(raw: Any) -> list[str]:
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        raise ArenaValidationError(f"target_regimes 必须为 3 档气象数组，可选 {MACRO_REGIMES}", error_code="invalid_target_regimes")
    clean: list[str] = []
    for it in items:
        u = str(it or "").strip().upper()
        if u not in MACRO_REGIMES:
            raise ArenaValidationError(f"非法宏观气象 {it!r}（仅允许 {MACRO_REGIMES}）", error_code="invalid_target_regimes")
        if u not in clean:
            clean.append(u)
    if not clean:
        raise ArenaValidationError(f"target_regimes 不能为空（请从 {MACRO_REGIMES} 中选择 1~3 项）", error_code="invalid_target_regimes")
    return clean


def _load_scope_episodes(storage: ArenaStorage, seat: dict[str, Any], scope: str) -> list[dict[str, Any]]:
    aid = str(seat["agent_id"])
    live_uid = str(seat.get("sim_uid") or f"arena_{aid}")
    sim_root = storage.base_dir.parent / "sim" / "universes"
    uids: list[str] = []
    if scope == "live":
        uids.append(live_uid)
    elif scope == "campaign":
        camp_doc = storage.load_replay_campaigns(aid)
        camp_ids = list((camp_doc.get("campaigns") or {}).keys()) if isinstance(camp_doc, dict) else []
        for u in dict.fromkeys([seat.get("active_replay_uid"), *(seat.get("replay_uids") or []), *camp_ids]):
            if u and str(u) != live_uid:
                uids.append(str(u))
    execs: list[dict[str, Any]] = []
    decs: list[dict[str, Any]] = []
    for uid in uids:
        udir = sim_root / uid
        execs.extend(read_jsonl_safe(udir / "executions.jsonl"))
        decs.extend(read_jsonl_safe(udir / "decisions.jsonl"))
    pbs = load_playbooks_doc(storage, aid).get("playbooks") or []
    ov_doc = read_json_safe(storage.agent_dir(aid) / "playbook_tag_overrides.json", None)
    tag_ovs = [x for x in (ov_doc.get("overrides") or []) if isinstance(x, dict)] if isinstance(ov_doc, dict) else []
    return build_position_episodes(execs, decs, registered_playbooks=pbs, tag_overrides=tag_ovs)


def _current_version_in_regime_episodes(pb: dict[str, Any], live_episodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pid = str(pb.get("playbook_id") or "")
    targets = {str(r).upper() for r in (pb.get("target_regimes") or []) if str(r).upper() in MACRO_REGIMES}
    reset_d8 = norm_d8(pb.get("version_reset_date") or "")
    out: list[dict[str, Any]] = []
    ver_num = int(pb.get("version") or 1)
    for ep in live_episodes:
        if str(ep.get("playbook_id") or "") != pid:
            continue
        if ver_num > 1 and reset_d8 and norm_d8(ep.get("entry_date")) < reset_d8:
            continue
        if targets and str(ep.get("entry_regime") or "") not in targets:
            continue
        out.append(ep)
    return out


def manage_playbooks_op(
    storage: ArenaStorage,
    auth: Any,
    seat: dict[str, Any],
    *,
    action: str = "list",
    session_epoch: int | None = None,
    playbook_id: str = "",
    name: str = "",
    target_regimes: list[str] | None = None,
    entry_rule: str = "",
    exit_rule: str = "",
    default_risk_r: float | None = None,
    initial_status: str = "DRAFT",
    target_status: str = "",
    emergency_reset: bool = False,
    reason: str = "",
    source_scope: str = "live",
    today_macro_regime: str = "",
    order_id: str = "",
    exec_id: str = "",
    ts_code: str = "",
    match_logic_tag: str = "",
    trade_date: str = "",
    date_from: str = "",
    date_to: str = "",
    client_role: str = "main",
) -> dict[str, Any]:
    """维护席位唯一真理源 playbooks.json（槽位上限 2->3、双轨晋级、满 5 笔硬锁 + 紧急重置阀、自动变更台账）。"""
    aid = str(seat["agent_id"])
    act = str(action or "list").strip().lower()
    path = _evo_ops.playbooks_path(storage, aid)

    if act == "list":
        doc = load_playbooks_doc(storage, aid)
        live_eps = _load_scope_episodes(storage, seat, "live")
        live_uid = str(seat.get("sim_uid") or f"arena_{aid}")
        live_execs = read_jsonl_safe(storage.base_dir.parent / "sim" / "universes" / live_uid / "executions.jsonl")
        ov_doc = read_json_safe(storage.agent_dir(aid) / "playbook_tag_overrides.json", None)
        tag_ovs = [x for x in (ov_doc.get("overrides") or []) if isinstance(x, dict)] if isinstance(ov_doc, dict) else []
        stats = {r["playbook_id"]: r for r in compute_playbook_regime_stats(live_eps, doc["playbooks"], today_macro_regime=today_macro_regime or None)}
        enriched = []
        for pb in doc["playbooks"]:
            st = stats.get(pb["playbook_id"]) or {}
            ver_eps = _current_version_in_regime_episodes(pb, live_eps)
            tagged_buys = sum(
                1 for e in live_execs
                if isinstance(e, dict) and str(e.get("side") or "").upper() == "BUY"
                and (
                    str(e.get("playbook_id") or "") == pb["playbook_id"]
                    or any(
                        str(ov.get("playbook_id") or "") == pb["playbook_id"]
                        and (
                            (ov.get("order_id") and ov.get("order_id") == e.get("order_id"))
                            or (ov.get("exec_id") and ov.get("exec_id") == e.get("exec_id"))
                            or (ov.get("ts_code") and str(ov.get("ts_code")).upper() == str(e.get("ts_code") or "").upper() and (not ov.get("trade_date") or norm_d8(ov.get("trade_date")) == norm_d8(e.get("trade_date"))))
                            or (ov.get("match_logic_tag") and str(ov.get("match_logic_tag")) == str(e.get("logic_tag") or e.get("hypothesis_tag") or ""))
                        )
                        for ov in tag_ovs
                    )
                )
            )
            enriched.append({
                **pb,
                "dormant_today": bool(st.get("dormant_today")),
                "current_version_samples": len(ver_eps),
                "tagged_buy_fills": tagged_buys,
                "sample_lock_remaining": max(0, LIVE_ACTIVE_MIN_EPISODES - len(ver_eps)),
                "in_regime": st.get("in_regime"),
                "off_regime": st.get("off_regime"),
            })
        return {
            "ok": True, "agent_id": aid, "schema_revision": doc.get("schema_revision", 0),
            "slot_used": len(_formal_in_use(doc["playbooks"])),
            "slot_limit": _slot_limit_for(doc["playbooks"]),
            "active_live_count": count_active_live_playbooks(storage, aid),
            "tag_overrides_count": len(tag_ovs),
            "playbooks": enriched,
        }

    auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    pid = str(playbook_id or "").strip()
    if act == "create":
        f_errs: list[dict[str, str]] = []
        if not pid or pid.upper() == "EXPLORE" or not _PB_ID_RE.fullmatch(pid):
            f_errs.append({"field": "playbook_id", "issue": f"playbook_id={playbook_id!r} 非法（须以字母开头、2~32 位字母/数字/_/-，且不能为内置 EXPLORE）"})
        init_st = str(initial_status or "DRAFT").strip().upper()
        if init_st not in ("DRAFT", "INCUBATING"):
            f_errs.append({"field": "initial_status", "issue": "新建招式初始状态仅允许 DRAFT 或 INCUBATING（ACTIVE 须经实盘 5 完整回合晋级）"})
        regs: list[str] = []
        try:
            regs = _normalize_target_regimes(target_regimes)
        except ArenaValidationError as exc:
            f_errs.append({"field": "target_regimes", "issue": str(exc)})
        er, xr = str(entry_rule or "").strip(), str(exit_rule or "").strip()
        if len(er) < 6:
            f_errs.append({"field": "entry_rule", "issue": "entry_rule 须至少 6 字"})
        if len(xr) < 6:
            f_errs.append({"field": "exit_rule", "issue": "exit_rule 须至少 6 字"})
        dr = 0.5
        try:
            dr = float(default_risk_r if default_risk_r is not None else 0.5)
            if not (0.1 <= dr <= 2.0):
                f_errs.append({"field": "default_risk_r", "issue": "default_risk_r 须在 [0.1, 2.0] 范围内"})
        except (TypeError, ValueError):
            f_errs.append({"field": "default_risk_r", "issue": "default_risk_r 须为 [0.1, 2.0] 数值"})
        if f_errs:
            first_code = "invalid_playbook_id" if any(e["field"] == "playbook_id" for e in f_errs) else "invalid_playbook_fields"
            raise ArenaValidationError("；".join(f"{e['field']}: {e['issue']}" for e in f_errs), error_code=first_code, details={"field_errors": f_errs})
    elif act == "tag_history":
        if not pid or (pid.upper() != "EXPLORE" and not _PB_ID_RE.fullmatch(pid)):
            raise ArenaValidationError(f"playbook_id={playbook_id!r} 非法", error_code="invalid_playbook_id", details={"field_errors": [{"field": "playbook_id", "issue": "须为合法招式 ID 或 EXPLORE"}]})
    elif not pid or pid.upper() == "EXPLORE" or not _PB_ID_RE.fullmatch(pid):
        raise ArenaValidationError(
            f"playbook_id={playbook_id!r} 非法（须以字母开头、2~32 位字母/数字/_/-，且不能为内置 EXPLORE）",
            error_code="invalid_playbook_id",
            details={"field_errors": [{"field": "playbook_id", "issue": "须以字母开头、2~32 位字母/数字/_/-，且不能为 EXPLORE"}]},
        )

    with exclusive_lock(path):
        doc = load_playbooks_doc(storage, aid)
        pbs: list[dict[str, Any]] = list(doc["playbooks"])
        idx = next((i for i, p in enumerate(pbs) if str(p.get("playbook_id") or "") == pid), None)
        today8 = now_sh().strftime("%Y%m%d")

        if act == "create":
            if idx is not None:
                raise ArenaValidationError(f"招式 {pid} 已存在，请使用 action='update'", error_code="playbook_exists")
            limit = _slot_limit_for(pbs)
            if len(_formal_in_use(pbs)) >= limit:
                raise ArenaValidationError(
                    f"正式招式槽位已满（{len(_formal_in_use(pbs))}/{limit}）：新手上限 2 槽，名下拥有 ≥1 条实盘 ACTIVE 招式后解锁第 3 槽（或先淘汰旧招式，临时试错请用内置 EXPLORE）",
                    error_code="playbook_slot_limit_reached",
                    details={"slot_used": len(_formal_in_use(pbs)), "slot_limit": limit},
                )
            init_st = str(initial_status or "DRAFT").strip().upper()
            if init_st not in ("DRAFT", "INCUBATING"):
                raise ArenaValidationError("新建招式初始状态仅允许 DRAFT 或 INCUBATING（ACTIVE 必须经实盘 5 完整回合晋级）", error_code="invalid_initial_status")
            regs = _normalize_target_regimes(target_regimes)
            er, xr = str(entry_rule or "").strip(), str(exit_rule or "").strip()
            if len(er) < 6 or len(xr) < 6:
                raise ArenaValidationError("entry_rule 与 exit_rule 均须至少 6 字", error_code="invalid_playbook_rules")
            dr = float(default_risk_r if default_risk_r is not None else 0.5)
            if not (0.1 <= dr <= 2.0):
                raise ArenaValidationError("default_risk_r 须在 [0.1, 2.0] 范围内", error_code="invalid_default_risk_r")
            rec = {
                "playbook_id": pid, "name": str(name or pid).strip()[:40],
                "target_regimes": regs, "entry_rule": er[:240], "exit_rule": xr[:240],
                "default_risk_r": round(dr, 2), "status": init_st, "version": 1,
                "version_reset_date": today8, "created_at": now_str(), "last_changed_at": now_str(),
            }
            pbs.append(rec)
            doc["playbooks"], doc["schema_revision"], doc["updated_at"] = pbs, int(doc.get("schema_revision") or 0) + 1, now_str()
            atomic_write_json(path, redact_tokens(doc))
            _evo_ops.append_strategy_changelog(
                storage, aid, target=f"playbook:{pid}", before=None, after=rec,
                reason=reason or "新建招式", source="manage_playbooks:create", version=1,
            )
            return {"ok": True, "action": "create", "playbook": rec, "slot_used": len(_formal_in_use(pbs)), "slot_limit": _slot_limit_for(pbs)}

        if act == "tag_history":
            if pid.upper() != "EXPLORE" and idx is None:
                raise ArenaValidationError(f"招式不存在: {pid}（请先 create 注册后再补标历史流水）", error_code="playbook_not_found")
            if not any(str(x or "").strip() for x in (order_id, exec_id, ts_code, match_logic_tag, trade_date, date_from, date_to)):
                raise ArenaValidationError("tag_history 至少需提供一个匹配条件（order_id / exec_id / ts_code / match_logic_tag / trade_date）", error_code="missing_tag_filter")
            ov_path = storage.agent_dir(aid) / "playbook_tag_overrides.json"
            ov_doc = read_json_safe(ov_path, None)
            ovs = [x for x in (ov_doc.get("overrides") or []) if isinstance(x, dict)] if isinstance(ov_doc, dict) else []
            rule_ov = {
                "playbook_id": "EXPLORE" if pid.upper() == "EXPLORE" else pid,
                "order_id": str(order_id or "").strip(),
                "exec_id": str(exec_id or "").strip(),
                "ts_code": str(ts_code or "").strip().upper(),
                "match_logic_tag": str(match_logic_tag or "").strip(),
                "trade_date": norm_d8(trade_date) if trade_date else "",
                "date_from": norm_d8(date_from) if date_from else "",
                "date_to": norm_d8(date_to) if date_to else "",
                "reason": str(reason or "历史成交招式补标")[:200],
                "updated_at": now_str(),
            }
            sig_keys = ("order_id", "exec_id", "ts_code", "match_logic_tag", "trade_date", "date_from", "date_to")
            ovs = [x for x in ovs if tuple(x.get(k) or "" for k in sig_keys) != tuple(rule_ov[k] for k in sig_keys)]
            ovs.append(rule_ov)
            atomic_write_json(ov_path, redact_tokens({"schema_version": 1, "agent_id": aid, "updated_at": now_str(), "overrides": ovs}))
            _evo_ops.append_strategy_changelog(storage, aid, target=f"tag_history:{pid}", before=None, after=rule_ov, reason=rule_ov["reason"], source="manage_playbooks:tag_history")
            return {"ok": True, "action": "tag_history", "override": rule_ov, "total_overrides": len(ovs)}

        if idx is None:
            raise ArenaValidationError(f"招式不存在: {pid}", error_code="playbook_not_found")
        cur = copy.deepcopy(pbs[idx])
        before_snap = copy.deepcopy(cur)

        if act == "update":
            if str(cur.get("status") or "").upper() == "RETIRED":
                raise ArenaValidationError(f"已淘汰招式 {pid} 不可修改（如需复用请新建版本或新招式）", error_code="playbook_retired")
            changes: dict[str, Any] = {}
            if name:
                changes["name"] = str(name).strip()[:40]
            if target_regimes is not None:
                changes["target_regimes"] = _normalize_target_regimes(target_regimes)
            if entry_rule:
                changes["entry_rule"] = str(entry_rule).strip()[:240]
            if exit_rule:
                changes["exit_rule"] = str(exit_rule).strip()[:240]
            if default_risk_r is not None:
                dr = float(default_risk_r)
                if not (0.1 <= dr <= 2.0):
                    raise ArenaValidationError("default_risk_r 须在 [0.1, 2.0] 范围内", error_code="invalid_default_risk_r")
                changes["default_risk_r"] = round(dr, 2)
            if not changes:
                raise ArenaValidationError("未提供任何需要更新的字段", error_code="empty_update")

            touches_core = any(k in changes and changes[k] != cur.get(k) for k in CORE_RULE_FIELDS)
            live_eps = _load_scope_episodes(storage, seat, "live")
            ver_eps = _current_version_in_regime_episodes(cur, live_eps)
            used_reset = False
            if touches_core and str(cur.get("status") or "").upper() in ("INCUBATING", "ACTIVE") and len(ver_eps) < LIVE_ACTIVE_MIN_EPISODES:
                if not emergency_reset:
                    raise ArenaError(
                        f"防摇摆硬锁拦截：招式 {pid} v{cur['version']} 当前实盘对口完整回合仅 {len(ver_eps)}/{LIVE_ACTIVE_MIN_EPISODES} 笔，满 5 笔前禁止修改核心规则。若确需修复致命 Bug，请显式传 emergency_reset=True 与 reason（代价：版本号+1 且样本进度归零重计）。",
                        status_code=409, error_code="playbook_sample_lock",
                        details={"playbook_id": pid, "version": cur["version"], "samples": len(ver_eps), "required": LIVE_ACTIVE_MIN_EPISODES},
                    )
                if len(str(reason or "").strip()) < 6:
                    raise ArenaValidationError("emergency_reset=True 必须填写不少于 6 字的致命 Bug 修复理由 reason", error_code="missing_reset_reason")
                cur["version"] = int(cur.get("version") or 1) + 1
                cur["version_reset_date"] = today8
                used_reset = True
            elif touches_core and len(ver_eps) >= LIVE_ACTIVE_MIN_EPISODES:
                cur["version"] = int(cur.get("version") or 1) + 1
                cur["version_reset_date"] = today8

            cur.update(changes)
            cur["last_changed_at"] = now_str()
            pbs[idx] = cur
            doc["playbooks"], doc["schema_revision"], doc["updated_at"] = pbs, int(doc.get("schema_revision") or 0) + 1, now_str()
            atomic_write_json(path, redact_tokens(doc))
            _evo_ops.append_strategy_changelog(
                storage, aid, target=f"playbook:{pid}", before=before_snap, after=cur,
                reason=reason or "招式参数迭代", source="manage_playbooks:update",
                emergency_reset=used_reset, samples_since_last_change=len(ver_eps), version=cur["version"],
            )
            return {"ok": True, "action": "update", "emergency_reset": used_reset, "playbook": cur}

        if act == "promote":
            cur_st = str(cur.get("status") or "DRAFT").upper()
            if cur_st == "RETIRED":
                raise ArenaValidationError(f"已淘汰招式 {pid} 不可晋升（如需复用请新建版本或新招式）", error_code="playbook_retired")
            dst = str(target_status or ("INCUBATING" if cur_st == "DRAFT" else "ACTIVE")).upper()
            if cur_st == "DRAFT" and dst == "INCUBATING":
                camp_eps = [e for e in _load_scope_episodes(storage, seat, "campaign") if str(e.get("playbook_id") or "") == pid]
                camp_pnl = sum(float(e.get("pnl") or 0.0) for e in camp_eps)
                camp_rs = [float(e["r_multiple"]) for e in camp_eps if e.get("r_multiple") is not None]
                camp_er = (sum(camp_rs) / len(camp_rs)) if camp_rs else 0.0
                if len(camp_eps) < CAMPAIGN_UNLOCK_MIN_EPISODES or camp_pnl <= 0 or (camp_rs and camp_er <= 0):
                    raise ArenaError(
                        f"战役练功解锁门限未达：招式 {pid} 需历史战役/道场满 {CAMPAIGN_UNLOCK_MIN_EPISODES} 笔完整回合且正期望方可从 DRAFT 解锁为 INCUBATING（当前 {len(camp_eps)}/{CAMPAIGN_UNLOCK_MIN_EPISODES} 笔，净盈亏={camp_pnl:.2f}）。",
                        status_code=409, error_code="campaign_unlock_not_met",
                        details={"campaign_episodes": len(camp_eps), "required": CAMPAIGN_UNLOCK_MIN_EPISODES, "net_pnl": round(camp_pnl, 2)},
                    )
                cur["status"], cur["last_changed_at"] = "INCUBATING", now_str()
            elif dst == "ACTIVE":
                if str(source_scope or "live").strip().lower() != "live":
                    raise ArenaError("严禁凭历史战役/道场虚拟样本直接晋级 ACTIVE，必须使用实盘 live 对口气象样本。", status_code=409, error_code="campaign_cannot_promote_active")
                live_eps = _load_scope_episodes(storage, seat, "live")
                ver_eps = _current_version_in_regime_episodes(cur, live_eps)
                net_pnl = sum(float(e.get("pnl") or 0.0) for e in ver_eps)
                rs = [float(e["r_multiple"]) for e in ver_eps if e.get("r_multiple") is not None]
                exp_r = (sum(rs) / len(rs)) if rs else None
                if len(ver_eps) < LIVE_ACTIVE_MIN_EPISODES or net_pnl <= 0 or (exp_r is not None and exp_r <= 0):
                    raise ArenaError(
                        f"实盘晋级 ACTIVE 门限未达：需实盘对口气象满 {LIVE_ACTIVE_MIN_EPISODES} 个完整持仓回合且税费后正期望（当前 {len(ver_eps)}/{LIVE_ACTIVE_MIN_EPISODES}，净盈亏={net_pnl:.2f}，E(R)={exp_r}）。",
                        status_code=409, error_code="live_promotion_not_met",
                        details={"live_in_regime_episodes": len(ver_eps), "required": LIVE_ACTIVE_MIN_EPISODES, "net_pnl": round(net_pnl, 2), "expectancy_r": exp_r},
                    )
                cur["status"], cur["last_changed_at"] = "ACTIVE", now_str()
            else:
                raise ArenaValidationError(f"不支持的状态跃迁 {cur_st} -> {dst}", error_code="invalid_promotion_transition")
            pbs[idx] = cur
            doc["playbooks"], doc["schema_revision"], doc["updated_at"] = pbs, int(doc.get("schema_revision") or 0) + 1, now_str()
            atomic_write_json(path, redact_tokens(doc))
            _evo_ops.append_strategy_changelog(
                storage, aid, target=f"playbook:{pid}", before=before_snap, after=cur,
                reason=reason or f"晋级 {cur_st}->{cur['status']}", source="manage_playbooks:promote", version=cur["version"],
            )
            return {"ok": True, "action": "promote", "playbook": cur, "slot_limit": _slot_limit_for(pbs)}

        if act == "retire":
            if str(cur.get("status") or "").upper() in ("INCUBATING", "ACTIVE") and str(source_scope or "live").strip().lower() == "campaign":
                raise ArenaError("严禁凭战役虚拟样本淘汰实盘招式。", status_code=409, error_code="campaign_cannot_retire_live")
            cur["status"], cur["retired_reason"], cur["last_changed_at"] = "RETIRED", str(reason or "样本证伪淘汰")[:200], now_str()
            pbs[idx] = cur
            doc["playbooks"], doc["schema_revision"], doc["updated_at"] = pbs, int(doc.get("schema_revision") or 0) + 1, now_str()
            atomic_write_json(path, redact_tokens(doc))
            _evo_ops.append_strategy_changelog(
                storage, aid, target=f"playbook:{pid}", before=before_snap, after=cur,
                reason=cur["retired_reason"], source="manage_playbooks:retire", version=cur["version"],
            )
            return {"ok": True, "action": "retire", "playbook": cur}

        raise ArenaValidationError(f"未知 manage_playbooks action={action!r}（可选 list/create/update/promote/retire）", error_code="invalid_action")


def build_resume_evolution_brief(storage: ArenaStorage, agent_id: str) -> dict[str, Any]:
    """生成 arena_resume 专用极简进化摘要（硬控 <= 120 tokens）。"""
    doc = load_playbooks_doc(storage, agent_id)
    pbs = [
        f"{p['playbook_id']}:{p['status']}:v{p.get('version', 1)}({','.join(p.get('target_regimes') or [])})"
        for p in doc["playbooks"]
        if isinstance(p, dict) and str(p.get("status") or "").upper() != "RETIRED"
    ][:3]
    j_rows = read_jsonl_safe(_evo_ops.journal_path(storage, agent_id))
    last_j = j_rows[-1] if j_rows else {}
    return {
        "rev": int(doc.get("schema_revision") or 0),
        "active_n": count_active_live_playbooks(storage, agent_id),
        "playbooks": pbs,
        "last_journal_date": str(last_j.get("trade_date") or ""),
        "last_note": str(last_j.get("note") or "")[:48],
    }


def run_buy_evolution_guards(
    storage: ArenaStorage,
    seat: dict[str, Any],
    *,
    validated: dict[str, Any],
    hypothesis_tag: str,
    quote: dict[str, Any] | None,
    acct_detail: dict[str, Any] | None,
    preview: dict[str, Any] | None,
) -> dict[str, Any]:
    """买单前置进化风控：1R 分母下限校验 + A 股 100 股整手豁免/超尺度拦截。"""
    if str(validated.get("side") or "").upper() != "BUY":
        return {"min_lot_rounded": False, "warnings": []}
    ref_px = float(validated.get("price") or (quote.get("last") if isinstance(quote, dict) else 0.0) or 0.0)
    sl = validated.get("stop_loss_1r")
    atr20 = (quote.get("atr20") if isinstance(quote, dict) else None)
    fl = validate_stop_loss_1r_floor(ref_px, sl, atr20=atr20)
    if not fl["ok"]:
        raise ArenaValidationError(
            f"1R 分母防刷拦截：买入价 {ref_px:.3f} 与止损位 {float(sl):.3f} 间距 {fl['actual_dist']:.3f} 小于允许下限 {fl['min_dist']:.3f}（须 >= max(1.5% 股价, 0.5*ATR20, 3 ticks)），请将 stop_loss_1r 调低至 <= {fl['min_stop_price_max']:.3f}。",
            error_code="stop_loss_1r_too_narrow",
            details=fl,
        )
    pv_in = (preview or {}).get("preview") if isinstance(preview, dict) else {}
    eff_qty = int(validated.get("qty") or (pv_in.get("qty") if isinstance(pv_in, dict) else 0) or 0)
    summary = (acct_detail or {}).get("summary") if isinstance(acct_detail, dict) else {}
    uni = (acct_detail or {}).get("universe") if isinstance(acct_detail, dict) else {}
    equity = float((summary or {}).get("equity") or (uni or {}).get("cash") or 0.0)
    doc = load_playbooks_doc(storage, seat["agent_id"])
    pb = next((p for p in doc["playbooks"] if isinstance(p, dict) and p.get("playbook_id") == hypothesis_tag), None)
    is_inc = bool(pb and str(pb.get("status") or "").upper() == "INCUBATING")
    lot_res = evaluate_min_lot_rounding(qty=eff_qty, ref_price=ref_px, stop_loss_1r=sl, equity=equity, is_incubating=is_inc)
    if lot_res.get("blocked"):
        raise ArenaValidationError(str(lot_res["message"]), error_code="OUT_OF_ACCOUNT_SCALE", details=lot_res)
    warns = ["min_lot_rounded:100股整手轻仓豁免"] if lot_res.get("min_lot_rounded") else []
    return {"min_lot_rounded": bool(lot_res.get("min_lot_rounded")), "warnings": warns}
