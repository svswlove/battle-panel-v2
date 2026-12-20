# -*- coding: utf-8 -*-
"""tests/test_pet_strength.py · 独立纯计算模块（XP/等级 + 五维战力 + 反差诊断 + 边界测试）。"""
from __future__ import annotations

import math
import re
from pathlib import Path

from app.plugins.agent_arena import pet_strength as ps

PLUGIN_FILE = Path(__file__).resolve().parents[1] / "pet_strength.py"


def test_xp_exact_boundaries_and_squad_bonus() -> None:
    expected = [(0, 1, 100, 0.0), (99, 1, 100, 99.0), (100, 2, 300, 0.0), (299, 2, 300, 99.5), (300, 3, 600, 0.0)]
    for target_xp, lv, next_xp, pct in expected:
        # 构造精确 base_xp：用 watch_sessions=0 无法造出 99，直接测 0/100/300 并用 dungeon/nightly 验证单调边界
        if target_xp % 10 == 0:
            res = ps.compute_pet_xp_level({"watch_sessions": target_xp // 10})
            assert (res["xp"], res["level"], res["next_level_xp"], res["progress_pct"]) == (target_xp, lv, next_xp, pct)
    # 通过 _level_floor_xp 与内部公式断言 99 / 299 的精确跨级边界
    for raw_xp, lv, next_xp in [(99, 1, 100), (299, 2, 300)]:
        unit = (2 * raw_xp) // ps.LEVEL_BASE_STEP
        calc_lv = max(1, (1 + math.isqrt(1 + 4 * unit)) // 2)
        assert calc_lv == lv and ps._level_floor_xp(calc_lv + 1) == next_xp

    base = {"watch_sessions": 5, "dungeon_completions": 3, "nightly_reviews": 4, "weekly_reviews": 1}
    solo = ps.compute_pet_xp_level(base)
    assert (solo["xp"], solo["level"], solo["title"], solo["progress_pct"]) == (400, 3, "盘感新星", 33.3)
    squad = ps.compute_pet_xp_level({**base, "is_squad": True})
    assert squad["xp"] == 480 and squad["xp_breakdown"]["squad_bonus_xp"] == 80
    assert 0.0 <= squad["progress_pct"] <= 100.0


def test_xp_titles_and_no_punish() -> None:
    neg = ps.compute_pet_xp_level({"watch_sessions": -5, "dungeon_completions": -1, "nightly_reviews": "bad"})
    assert (neg["xp"], neg["level"], neg["title"]) == (0, 1, "见习猫")
    assert ps.compute_pet_xp_level({"dungeon_completions": 30})["title"] == "稳健狙击手"
    assert ps.compute_pet_xp_level({"dungeon_completions": 90})["title"] == "操盘老手"
    assert ps.compute_pet_xp_level({"dungeon_completions": 210})["title"] == "传奇掌门"


def test_empty_new_pet_neutral_baseline() -> None:
    res = ps.compute_pet_strength({})
    assert res["radar"]["offense"] == 50.0
    assert res["radar"]["defense"] == 50.0
    assert res["radar"]["discipline"] == 50.0
    assert res["radar"]["sharpness"] == 50.0
    assert res["radar"]["diligence"] == 0.0
    assert "手痒劳模 · 越忙越亏" not in res["tags"]


def test_percentage_inputs_have_no_cliff_and_drawdown_symmetry() -> None:
    r1 = ps.compute_pet_strength({"max_drawdown_pct": 10.0, "stop_loss_1r_rate": 1.0})
    r2 = ps.compute_pet_strength({"max_drawdown_pct": 10.0, "stop_loss_1r_rate": 1.01})
    assert abs(r2["radar"]["defense"] - r1["radar"]["defense"]) < 0.1
    assert r1["radar"]["defense"] < 50.0  # 1.0 明确代表 1%，绝非 100%

    d_neg = ps.compute_pet_strength({"max_drawdown_pct": -12.0, "stop_loss_1r_rate": 80.0})
    d_pos = ps.compute_pet_strength({"max_drawdown_pct": 12.0, "stop_loss_1r_rate": 80.0})
    assert d_neg["radar"]["defense"] == d_pos["radar"]["defense"]


def test_radar_normalized_and_decoupled_from_xp() -> None:
    res = ps.compute_pet_strength({
        "return_pct": 18.0, "recent_return_pct": 12.0, "best_win_pct": 10.5,
        "max_drawdown_pct": 4.0, "stop_loss_1r_rate": 92.0,
        "closed_trades": 25, "gross_profit": 18000, "gross_loss": 7500,
        "expectancy_r": 0.65, "tilt_violations": 0,
        "wake_hit_rate": 72.0, "wake_sample_count": 20, "timing_quality_score": 78.0,
        "dungeon_completions": 6, "nightly_reviews": 5, "weekly_reviews": 1,
        "squad_appearances": 4, "avg_ops_per_period": 2.5,
    })
    assert set(res["radar"].keys()) == {"offense", "defense", "discipline", "sharpness", "diligence"}
    for score in res["radar"].values():
        assert 0.0 <= score <= 100.0 and math.isfinite(score)
    assert res["meta"]["profit_factor_safe"] == 2.4
    assert "纪律严明 · 知行合一" in res["tags"]

    idle = ps.compute_pet_strength({
        "return_pct": 0.0, "max_drawdown_pct": 15.0,
        "watch_sessions": 500, "dungeon_completions": 100, "nightly_reviews": 100,
    })
    assert idle["radar"]["defense"] < 55.0 and idle["radar"]["diligence"] > 50.0


def test_zero_loss_small_sample_profit_factor_dampening() -> None:
    one_lucky = ps.compute_pet_strength({
        "return_pct": 2.0, "closed_trades": 1, "gross_profit": 5000.0,
        "gross_loss": 0.0, "expectancy_r": 2.5, "tilt_violations": 0,
    })
    assert one_lucky["meta"]["profit_factor_safe"] == ps.PROFIT_FACTOR_CAP
    assert one_lucky["radar"]["discipline"] < 75.0 and one_lucky["meta"]["small_sample"] is True

    many_wins = ps.compute_pet_strength({
        "return_pct": 22.0, "closed_trades": 30, "gross_profit": 45000.0,
        "gross_loss": 0.0, "expectancy_r": 1.4, "tilt_violations": 0,
    })
    assert many_wins["radar"]["discipline"] > one_lucky["radar"]["discipline"]


def test_contrast_tag_hyperactive_loser_and_recent_loss() -> None:
    hyper_loser = ps.compute_pet_strength({
        "return_pct": -11.5, "best_win_pct": 2.0, "max_drawdown_pct": 16.0,
        "stop_loss_1r_rate": 45.0, "closed_trades": 40, "gross_profit": 6000.0,
        "gross_loss": 13000.0, "expectancy_r": -0.35, "tilt_violations": 3,
        "dungeon_completions": 18, "nightly_reviews": 15, "weekly_reviews": 3,
        "squad_appearances": 12, "avg_ops_per_period": 11.5,
    })
    assert hyper_loser["radar"]["diligence"] >= 70.0 and hyper_loser["radar"]["offense"] <= 35.0
    assert "手痒劳模 · 越忙越亏" in hyper_loser["tags"]
    assert hyper_loser["verdict"] == "勤奋拉满 · 收益偏弱"

    # 微小正累计收益 + 大单盈利 + 近期大幅亏损 + 高勤奋 -> 仍须命中「手痒劳模」
    recent_bleed = ps.compute_pet_strength({
        "return_pct": 0.5, "recent_return_pct": -20.0, "best_win_pct": 15.0,
        "dungeon_completions": 20, "nightly_reviews": 20, "weekly_reviews": 4,
        "squad_appearances": 15, "avg_ops_per_period": 12.0,
    })
    assert recent_bleed["radar"]["diligence"] >= 70.0
    assert "手痒劳模 · 越忙越亏" in recent_bleed["tags"]


def test_profile_nan_inf_safety_and_scoped_no_write_check() -> None:
    profile = ps.compute_pet_profile({
        "return_pct": float("nan"), "max_drawdown_pct": float("inf"),
        "profit_factor": float("inf"), "closed_trades": 2,
        "avg_ops_per_period": float("nan"), "wake_hit_rate": 150.0,
    })
    for score in profile["strength"]["radar"].values():
        assert 0.0 <= score <= 100.0 and math.isfinite(score)

    src = PLUGIN_FILE.read_text(encoding="utf-8")
    assert len(src.splitlines()) <= 350
    banned = (
        ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(", ".rmdir(",
        "os.remove(", "os.rename(", "os.replace(", "os.makedirs(", "shutil.",
        "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
        "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
        "requests.post", "requests.put", "requests.delete", "requests.patch",
        "urllib.request.urlopen", "httpx.post", "httpx.put", "subprocess.", "os.system(", "os.popen(", "Popen(",
    )
    hits = [tok for tok in banned if tok in src]
    assert not hits, f"forbidden write/network tokens in pet_strength.py: {hits}"
    assert not re.search(r"open\s*\([^)]{0,240}?,\s*[\"'](?:w|a|wb|ab|x|xb)[\"']", src)
    assert not re.search(r"^\s*(?:from|import)\s+tools\b", src, re.M)
