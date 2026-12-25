# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_evolution_phase2.py · Phase 2 招式库状态机、硬锁重置、1R/整手与半盲归一化单测。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.blind_mask import create_blind_spec, mask_payload
from tools.agent_arena.evolution_ops import changelog_path
from tools.agent_arena.playbook_ops import assign_pet_niche_profile, build_resume_evolution_brief, manage_playbooks_op
from tools.agent_arena.storage import ArenaStorage, estimate_tokens, now_sh, read_jsonl_safe
from tools.agent_arena.style_profiles import evaluate_min_lot_rounding, is_novice_survival_active, validate_stop_loss_1r_floor
from tools.agent_arena.trade_ops import place_order_op
from tools.agent_arena.validators import ToolTraceRecorder


def _seed_sim_episodes(sim_dir: Path, uid: str, playbook_id: str, count: int, *, regime: str = "空", stage: str = "冰点", win: bool = True, start_day: int = 10) -> None:
    udir = sim_dir / "universes" / uid
    udir.mkdir(parents=True, exist_ok=True)
    execs, decs = [], []
    for i in range(count):
        sym = f"60025{i}.SH"
        d_buy = f"202612{min(28, start_day + i):02d}"
        d_sell = f"202612{min(29, start_day + i + 1):02d}"
        oid = f"o_{uid}_{i}"
        sell_px = 11.0 if win else 9.0
        decs.append({
            "order_id": oid, "action": "BUY", "ts_code": sym, "trade_date": d_buy,
            "logic_tag": playbook_id, "stop_loss_1r": 9.5,
            "env_snapshot": {"regime": {"state": regime}, "sentiment": {"stage": stage, "score": 15 if regime == "空" else 68}},
        })
        execs.append({"exec_id": f"eb_{i}", "order_id": oid, "ts_code": sym, "side": "BUY", "qty": 1000, "price": 10.0, "fee": 3.0, "trade_date": d_buy, "ts": f"{d_buy} 09:40:00"})
        execs.append({"exec_id": f"es_{i}", "order_id": f"os_{i}", "ts_code": sym, "side": "SELL", "qty": 1000, "price": sell_px, "fee": 5.0, "trade_date": d_sell, "ts": f"{d_sell} 14:40:00"})
    (udir / "decisions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in decs) + "\n", encoding="utf-8")
    (udir / "executions.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in execs) + "\n", encoding="utf-8")


def test_playbook_slots_dual_track_promotion_hard_lock_and_emergency_reset(tmp_path: Path) -> None:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    storage = ArenaStorage(arena_dir)
    auth = AuthManager(storage)
    seat, _ = auth.create_seat("xq", "小乔")
    seat = storage.mutate_seat("xq", lambda s: s.update({"session_epoch": 1, "replay_uids": ["tm_camp_1"]}))

    # 1) 初始槽位上限 2 个
    r1 = manage_playbooks_op(storage, auth, seat, action="create", session_epoch=1, playbook_id="P1_ice", name="冰点反核", target_regimes=["HEADWIND"], entry_rule="冰点逆势抗跌放量首板承接", exit_rule="跌破1R走次日不板兑现", initial_status="DRAFT")
    assert r1["slot_used"] == 1 and r1["slot_limit"] == 2
    r2 = manage_playbooks_op(storage, auth, seat, action="create", session_epoch=1, playbook_id="P2_trend", name="顺风趋势", target_regimes=["TAILWIND"], entry_rule="主线多头回踩5日线承接", exit_rule="破10日线或1R离场", initial_status="INCUBATING")
    assert r2["slot_used"] == 2 and r2["slot_limit"] == 2
    with pytest.raises(ArenaValidationError) as exc_slot:
        manage_playbooks_op(storage, auth, seat, action="create", session_epoch=1, playbook_id="P3_extra", name="第三槽", target_regimes=["CHOPPY"], entry_rule="震荡轮动低吸承接", exit_rule="破位止损离场")
    assert exc_slot.value.error_code == "playbook_slot_limit_reached"

    # 2) 双轨隔离：Campaign 8 笔正期望解锁 DRAFT->INCUBATING，但严禁晋级 ACTIVE 或淘汰实盘
    with pytest.raises(ArenaError) as exc_c0:
        manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P1_ice", target_status="INCUBATING")
    assert exc_c0.value.error_code == "campaign_unlock_not_met"

    _seed_sim_episodes(sim_dir, "tm_camp_1", "P1_ice", 8, regime="空", stage="冰点", win=True)
    r_inc = manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P1_ice", target_status="INCUBATING")
    assert r_inc["playbook"]["status"] == "INCUBATING"

    with pytest.raises(ArenaError) as exc_ca:
        manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P1_ice", target_status="ACTIVE", source_scope="campaign")
    assert exc_ca.value.error_code == "campaign_cannot_promote_active"

    with pytest.raises(ArenaError) as exc_cr:
        manage_playbooks_op(storage, auth, seat, action="retire", session_epoch=1, playbook_id="P1_ice", source_scope="campaign")
    assert exc_cr.value.error_code == "campaign_cannot_retire_live"

    # 3) 防摇摆硬锁（<5 笔拦截）+ 带代价 emergency_reset=True（version+1 且归零重计）
    _seed_sim_episodes(sim_dir, seat["sim_uid"], "P1_ice", 2, regime="空", stage="冰点", win=False, start_day=10)
    with pytest.raises(ArenaError) as exc_lock:
        manage_playbooks_op(storage, auth, seat, action="update", session_epoch=1, playbook_id="P1_ice", entry_rule="改个新买点试试看")
    assert exc_lock.value.error_code == "playbook_sample_lock"

    r_rst = manage_playbooks_op(storage, auth, seat, action="update", session_epoch=1, playbook_id="P1_ice", entry_rule="修复止损条件致命逻辑错误", emergency_reset=True, reason="原止损表达式写反导致误触发")
    assert r_rst["emergency_reset"] is True
    assert r_rst["playbook"]["version"] == 2
    assert any(x.get("emergency_reset") for x in read_jsonl_safe(changelog_path(storage, "xq")))

    # 4) 实盘对口气象满 5 完整回合正期望 -> 晋级 ACTIVE 并解锁第 3 槽
    _seed_sim_episodes(sim_dir, seat["sim_uid"], "P1_ice", 5, regime="空", stage="冰点", win=True, start_day=now_sh().day)
    # version_reset_date 是今天（20261224），start_day=24 计入新版本
    r_act = manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P1_ice", target_status="ACTIVE")
    assert r_act["playbook"]["status"] == "ACTIVE"
    assert r_act["slot_limit"] == 3

    # 第 3 槽解锁成功
    r3 = manage_playbooks_op(storage, auth, seat, action="create", session_epoch=1, playbook_id="P3_chop", name="震荡低吸", target_regimes=["CHOPPY"], entry_rule="震荡期核心股缩量回踩均线", exit_rule="反弹遇压兑现破位止损")
    assert r3["slot_used"] == 3 and r3["slot_limit"] == 3

    # resume evolution_brief 硬控 <= 120 tokens
    brief = build_resume_evolution_brief(storage, "xq")
    assert brief["active_n"] == 1
    assert estimate_tokens(brief) <= 120

    # 5) 已淘汰招式不可再被 promote 回 ACTIVE / INCUBATING
    manage_playbooks_op(storage, auth, seat, action="retire", session_epoch=1, playbook_id="P3_chop", reason="样本证伪淘汰")
    with pytest.raises(ArenaValidationError) as exc_ret:
        manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P3_chop", target_status="ACTIVE")
    assert exc_ret.value.error_code == "playbook_retired"
    with pytest.raises(ArenaValidationError) as exc_ret2:
        manage_playbooks_op(storage, auth, seat, action="promote", session_epoch=1, playbook_id="P3_chop", target_status="INCUBATING")
    assert exc_ret2.value.error_code == "playbook_retired"


def test_1r_floor_min_lot_rounding_novice_unification_niche_and_semi_blind(tmp_path: Path) -> None:
    # 1R 分母防刷：10 元股价至少 0.15 元间距，0.5*ATR20=0.40 时至少 0.40 元间距
    assert validate_stop_loss_1r_floor(10.0, 9.95)["ok"] is False
    assert validate_stop_loss_1r_floor(10.0, 9.80)["ok"] is True
    assert validate_stop_loss_1r_floor(10.0, 9.70, atr20=0.80)["ok"] is False
    assert validate_stop_loss_1r_floor(10.0, 9.55, atr20=0.80)["ok"] is True

    # A 股 100 股整手试算：50 万账户买 1600 元高价股 100 股 -> 市值 32% > 30% -> OUT_OF_ACCOUNT_SCALE
    out_scale = evaluate_min_lot_rounding(qty=100, ref_price=1600.0, stop_loss_1r=1500.0, equity=500000.0, is_incubating=True)
    assert out_scale["blocked"] is True and out_scale["error_code"] == "OUT_OF_ACCOUNT_SCALE"

    # 50 万账户 INCUBATING 买 500 元股 100 股（市值 10% <= 25%，止损 460 -> 1R 风险 4000=0.8% <= 1.0%）-> min_lot_rounded=True
    rounded = evaluate_min_lot_rounding(qty=100, ref_price=500.0, stop_loss_1r=460.0, equity=500000.0, is_incubating=True)
    assert rounded["blocked"] is False and rounded["min_lot_rounded"] is True

    # 200/300 股整手同样受超尺度拦截（不得因 q != 100 绕过），非整手边界维持不拦
    out_200 = evaluate_min_lot_rounding(qty=200, ref_price=1600.0, stop_loss_1r=1500.0, equity=500000.0, is_incubating=True)
    assert out_200["blocked"] is True and out_200["error_code"] == "OUT_OF_ACCOUNT_SCALE"
    out_300 = evaluate_min_lot_rounding(qty=300, ref_price=1600.0, stop_loss_1r=1500.0, equity=500000.0, is_incubating=True)
    assert out_300["blocked"] is True and out_300["error_code"] == "OUT_OF_ACCOUNT_SCALE"
    assert evaluate_min_lot_rounding(qty=150, ref_price=1000.0, stop_loss_1r=950.0, equity=500000.0, is_incubating=True)["blocked"] is False

    # 新手毕业统一门禁：有 8 笔成交 + risk_contract 但 0 条 ACTIVE 招式 -> 仍处于新手保护期！
    nov_seat = {"onboarding_mode": "novice"}
    assert is_novice_survival_active(nov_seat, self_contract={"max_single_position_pct": 40.0}, fill_count=8, active_playbook_count=0) is True
    assert is_novice_survival_active(nov_seat, self_contract={"max_single_position_pct": 40.0}, fill_count=8, active_playbook_count=1) is False
    # 有 ACTIVE 招式但成交仅 5~7 笔 -> 不得提前毕业
    assert is_novice_survival_active(nov_seat, self_contract={"max_single_position_pct": 40.0}, fill_count=5, active_playbook_count=1) is True
    assert is_novice_survival_active(nov_seat, self_contract={"max_single_position_pct": 40.0}, fill_count=7, active_playbook_count=1) is True

    # 多宠感官透镜差异化：3 只宠物自动分到 3 种不同透镜
    seats_acc: list[dict[str, Any]] = []
    lens_ids: set[str] = set()
    for aid in ("xiaoqiao", "zhixia", "xiatian"):
        prof = assign_pet_niche_profile(aid, seats_acc)
        lens_ids.add(prof["id"])
        seats_acc.append({"agent_id": aid, "niche_profile": prof})
    assert len(lens_ids) == 3

    # 半盲归一化：基准价 100.00 归一化 + 匿名板块身位拓扑标签
    spec = create_blind_spec("tm_semi", "20261223", semi_blind=True)
    masked = mask_payload(spec, {
        "mainline_top": [{"code": "881153.TI", "name": "航运", "rank": 1, "grade": "A", "mainline_score": 88.0, "height": 3}],
        "quote": {"ts_code": "600256.SH", "name": "广汇能源", "prev_close": 8.0, "open": 8.0, "high": 8.4, "low": 7.8, "close": 8.2, "last": 8.2, "last_price": 8.2, "avg_cost": 8.1, "stop_loss_1r": 7.8},
    })
    assert masked["mainline_top"][0]["echelon_tag"] == "[主线题材SEC-A·热度#1·3连板]"
    assert "航运" not in json.dumps(masked, ensure_ascii=False)
    assert masked["quote"]["prev_close"] == 100.0
    assert masked["quote"]["close"] == 102.5
    assert masked["quote"]["high"] == 105.0
    # 快照持仓价格字段同步归一化，避免泄漏真实价格
    assert masked["quote"]["last_price"] == 102.5
    assert masked["quote"]["avg_cost"] == 101.25
    assert masked["quote"]["stop_loss_1r"] == 97.5
