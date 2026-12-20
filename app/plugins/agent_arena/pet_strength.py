# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/pet_strength.py · 独立纯计算模块：轻量化 XP/等级 + 五维战力雷达与反差诊断。

纯函数、零 I/O、零网络、零 `app -> tools` 导入（通过 cutover_gate._check_no_write_code）。
输入口径：所有 `*_pct` 与 `*_rate` 字段统一为 **0..100 百分数**（例如 85.0 表示 85%，1.0 表示 1%），不做 0..1 启发式猜单位。
XP/等级与五维战力彻底解耦：XP 只奖励参与度（无惩罚/不掉级），五维衡量真实交易质量；
保留「勤奋」（含每周期平均操作次数），与亏损/弱进攻形成真实反差诊断标签。
"""
from __future__ import annotations

import math
from typing import Any

XP_WATCH_SESSION = 10
XP_DUNGEON_COMPLETION = 50
XP_NIGHTLY_REVIEW = 30
XP_WEEKLY_REVIEW = 80
SQUAD_BONUS_MULTIPLIER = 1.20
LEVEL_BASE_STEP = 100

XP_TITLES: tuple[tuple[int, str], ...] = (
    (15, "传奇掌门"),
    (10, "操盘老手"),
    (6, "稳健狙击手"),
    (3, "盘感新星"),
    (1, "见习猫"),
)

SMALL_SAMPLE_K = 8.0
SHARPNESS_SAMPLE_K = 5.0
PROFIT_FACTOR_CAP = 3.0
NEUTRAL_SCORE = 50.0


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return lo if not math.isfinite(value) else max(lo, min(hi, value))


def _sf_opt(value: Any) -> float | None:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def _sf(value: Any, default: float = 0.0) -> float:
    parsed = _sf_opt(value)
    return default if parsed is None else parsed


def _si(value: Any, default: int = 0) -> int:
    parsed = _sf_opt(value)
    return default if parsed is None else max(0, int(parsed))


def _norm_rate_pct(value: Any, default: float = NEUTRAL_SCORE) -> float:
    """统一按百分数（0..100）钳制归一化；1.0 明确表示 1%，消除 0..1 断崖跳变。"""
    parsed = _sf_opt(value)
    return default if parsed is None else _clamp(parsed)


def _saturate(value: float, half_scale: float) -> float:
    """平滑饱和曲线：0 -> 0，value=half_scale -> 63.2，渐近 100。"""
    if value <= 0.0 or half_scale <= 0.0:
        return 0.0
    return _clamp(100.0 * (1.0 - math.exp(-value / half_scale)))


def _shrink(raw_score: float, sample_size: float, prior_k: float) -> float:
    """小样本向中性分 50 收缩，避免 1 笔运气单打出满分。"""
    n = max(0.0, sample_size)
    if n <= 0.0:
        return NEUTRAL_SCORE
    return _clamp(NEUTRAL_SCORE + (n / (n + max(1e-9, prior_k))) * (raw_score - NEUTRAL_SCORE))


def _level_floor_xp(level: int) -> int:
    lv = max(1, level)
    return LEVEL_BASE_STEP * (lv - 1) * lv // 2


def _resolve_title(level: int) -> str:
    for min_lv, title in XP_TITLES:
        if level >= min_lv:
            return title
    return "见习猫"


def compute_pet_xp_level(stats: dict[str, Any] | None) -> dict[str, Any]:
    """计算轻量化 XP、等级、称号与升级进度（只增不减，支持多宠组队 +20% 加成）。"""
    data = stats if isinstance(stats, dict) else {}
    watch_xp = _si(data.get("watch_sessions")) * XP_WATCH_SESSION
    dungeon_xp = _si(data.get("dungeon_completions")) * XP_DUNGEON_COMPLETION
    nightly_xp = _si(data.get("nightly_reviews")) * XP_NIGHTLY_REVIEW
    weekly_xp = _si(data.get("weekly_reviews")) * XP_WEEKLY_REVIEW
    base_xp = watch_xp + dungeon_xp + nightly_xp + weekly_xp

    is_squad = bool(data.get("is_squad", False))
    total_xp = max(0, int(round(base_xp * SQUAD_BONUS_MULTIPLIER)) if is_squad else base_xp)

    # 解方程 50 * (L - 1) * L <= total_xp 确定当前等级
    unit = max(0, (2 * total_xp) // LEVEL_BASE_STEP)
    level = max(1, (1 + math.isqrt(1 + 4 * unit)) // 2)
    while _level_floor_xp(level + 1) <= total_xp:
        level += 1
    while level > 1 and _level_floor_xp(level) > total_xp:
        level -= 1

    cur_floor = _level_floor_xp(level)
    next_level_xp = _level_floor_xp(level + 1)
    progress_pct = round(_clamp((total_xp - cur_floor) / max(1, next_level_xp - cur_floor) * 100.0), 1)
    return {
        "xp": total_xp,
        "level": level,
        "title": _resolve_title(level),
        "next_level_xp": next_level_xp,
        "progress_pct": progress_pct,
        "squad_bonus_applied": is_squad,
        "xp_breakdown": {
            "watch_xp": watch_xp,
            "dungeon_xp": dungeon_xp,
            "nightly_review_xp": nightly_xp,
            "weekly_review_xp": weekly_xp,
            "base_xp": base_xp,
            "squad_bonus_xp": total_xp - base_xp,
        },
    }


def _score_offense(data: dict[str, Any]) -> tuple[float, float, float, float | None]:
    """进攻分：累计/近期收益率（百分数）+ 最大单笔盈利贡献（空样本回退中性分 50）。"""
    cum_ret = _sf(data.get("return_pct"), 0.0)
    recent_opt = _sf_opt(data.get("recent_return_pct"))
    eff_ret = (0.35 * cum_ret + 0.65 * recent_opt) if recent_opt is not None else cum_ret
    ret_score = _clamp(50.0 + 50.0 * math.tanh(eff_ret / 15.0))

    best_win_opt = _sf_opt(data.get("best_win_pct"))
    closed_trades = _si(data.get("closed_trades"))
    if best_win_opt is None and closed_trades <= 0:
        win_contrib = NEUTRAL_SCORE
    else:
        win_contrib = _clamp(max(0.0, best_win_opt or 0.0) / 15.0 * 100.0)
    return round(_clamp(0.75 * ret_score + 0.25 * win_contrib), 1), cum_ret, eff_ret, recent_opt


def _score_defense(data: dict[str, Any]) -> float:
    """防守分：最大回撤控制优先（70%，按绝对值对称）+ 1R 止损执行率（30%，百分数 0..100）。"""
    dd_opt = _sf_opt(data.get("max_drawdown_pct"))
    dd_score = NEUTRAL_SCORE if dd_opt is None else _clamp(100.0 - abs(dd_opt) * 3.5)
    stop_rate = _norm_rate_pct(data.get("stop_loss_1r_rate"), default=NEUTRAL_SCORE)
    return round(_clamp(0.70 * dd_score + 0.30 * stop_rate), 1)


def _compute_profit_factor(data: dict[str, Any], closed_trades: int) -> float | None:
    """安全计算盈亏比（Profit Factor），零亏损场景返回有限封顶值而非 inf。"""
    pf_opt = _sf_opt(data.get("profit_factor"))
    if pf_opt is not None:
        return 0.0 if pf_opt < 0.0 else min(pf_opt, PROFIT_FACTOR_CAP)
    gp_opt, gl_opt = _sf_opt(data.get("gross_profit")), _sf_opt(data.get("gross_loss"))
    if gp_opt is None and gl_opt is None:
        return None
    gp, gl = max(0.0, gp_opt or 0.0), abs(gl_opt or 0.0)
    if gl <= 1e-9:
        return PROFIT_FACTOR_CAP if (gp > 0.0 and closed_trades > 0) else None
    return min(gp / gl, PROFIT_FACTOR_CAP)


def _score_discipline(data: dict[str, Any]) -> tuple[float, int, float | None]:
    """纪律分：盈亏比（小样本收缩）+ 期望值 R + 防上头纪律（零样本且无显式输入回退 50）。"""
    closed_trades = _si(data.get("closed_trades"))
    pf = _compute_profit_factor(data, closed_trades)
    if pf is None or closed_trades <= 0:
        pf_score = NEUTRAL_SCORE
    else:
        raw_pf = pf * 50.0 if pf < 1.0 else 50.0 + (min(pf, PROFIT_FACTOR_CAP) - 1.0) * 22.5
        pf_score = _shrink(_clamp(raw_pf, 0.0, 95.0), float(closed_trades), SMALL_SAMPLE_K)

    exp_opt = _sf_opt(data.get("expectancy_r"))
    if exp_opt is None or closed_trades <= 0:
        exp_score = NEUTRAL_SCORE
    else:
        exp_score = _shrink(_clamp(50.0 + 50.0 * math.tanh(exp_opt / 0.8)), float(closed_trades), SMALL_SAMPLE_K)

    tilt_rate_opt = _sf_opt(data.get("tilt_avoidance_rate"))
    tilt_viol_opt = _sf_opt(data.get("tilt_violations"))
    if tilt_rate_opt is not None:
        tilt_score = _norm_rate_pct(tilt_rate_opt, default=NEUTRAL_SCORE)
    elif tilt_viol_opt is not None or closed_trades > 0:
        tilt_score = _clamp(100.0 - _si(tilt_viol_opt) * 18.0)
    else:
        tilt_score = NEUTRAL_SCORE

    discipline = _clamp(0.50 * pf_score + 0.25 * exp_score + 0.25 * tilt_score)
    return round(discipline, 1), closed_trades, (round(pf, 2) if pf is not None else None)


def _score_sharpness(data: dict[str, Any]) -> float:
    """敏锐分：唤醒规则命中率（百分数 0..100，支持小样本收缩）+ 时机质量分。"""
    hit_opt = _sf_opt(data.get("wake_hit_rate"))
    raw_hit = _norm_rate_pct(hit_opt, default=NEUTRAL_SCORE) if hit_opt is not None else NEUTRAL_SCORE
    sample_opt = _sf_opt(data.get("wake_sample_count"))
    hit_score = (
        _shrink(raw_hit, max(0.0, sample_opt), SHARPNESS_SAMPLE_K)
        if (hit_opt is not None and sample_opt is not None)
        else raw_hit
    )
    timing_opt = _sf_opt(data.get("timing_quality_score"))
    timing_score = _clamp(timing_opt) if timing_opt is not None else NEUTRAL_SCORE
    return round(_clamp(0.65 * hit_score + 0.35 * timing_score), 1)


def _score_diligence(data: dict[str, Any]) -> float:
    """勤奋分（显式保留）：副本数 + 21:00 复盘 + 组队同台 + 每周期平均操作次数。"""
    dungeons = float(_si(data.get("dungeon_completions")))
    reviews = float(_si(data.get("nightly_reviews")) + _si(data.get("weekly_reviews")) * 2)
    squads = float(_si(data.get("squad_appearances")))
    avg_ops = max(0.0, _sf(data.get("avg_ops_per_period"), 0.0))
    diligence = _clamp(
        0.30 * _saturate(avg_ops, 4.0)
        + 0.30 * _saturate(dungeons, 8.0)
        + 0.25 * _saturate(reviews, 8.0)
        + 0.15 * _saturate(squads, 6.0)
    )
    return round(diligence, 1)


def diagnose_pet_contrast(
    radar: dict[str, float],
    *,
    return_pct: float,
    recent_return_pct: float | None = None,
    eff_return_pct: float | None = None,
    closed_trades: int = 0,
) -> tuple[list[str], str]:
    """根据五维分数与真实收益（含近期收益）生成反差诊断标签与一句话短评。

    注：`纪律严明 · 知行合一` 为独立执行力副标，允许有意地与 `手痒劳模 · 越忙越亏` 等主画像共存
    （例如严格执行止损但过度交易仍亏损的宠物）。
    """
    offense = _sf(radar.get("offense"), NEUTRAL_SCORE)
    defense = _sf(radar.get("defense"), NEUTRAL_SCORE)
    discipline = _sf(radar.get("discipline"), NEUTRAL_SCORE)
    diligence = _sf(radar.get("diligence"), 0.0)
    eff_ret = return_pct if eff_return_pct is None else eff_return_pct
    recent_losing = recent_return_pct is not None and recent_return_pct < 0.0

    tags: list[str] = []
    verdict = "均衡成长 · 稳步打磨"
    if diligence >= 70.0 and (return_pct < 0.0 or eff_ret < 0.0 or recent_losing or offense <= 35.0):
        tags.append("手痒劳模 · 越忙越亏")
        verdict = "勤奋拉满 · 收益偏弱"
    elif defense >= 80.0 and offense >= 70.0:
        tags.append("攻守兼备 · 六边形战士")
        verdict = "攻守均衡 · 战力在线"
    elif defense >= 80.0 and offense < 45.0:
        tags.append("铁血龟甲 · 稳字当头")
        verdict = "防守扎实 · 进攻偏保守"
    elif offense >= 75.0 and defense <= 40.0:
        tags.append("激进刺客 · 波动偏大")
        verdict = "进攻犀利 · 注意回撤"
    elif diligence <= 30.0 and return_pct > 5.0:
        tags.append("佛系狙击 · 少动多赚")
        verdict = "出手克制 · 效率出众"

    if discipline >= 75.0 and closed_trades >= int(SMALL_SAMPLE_K):
        tags.append("纪律严明 · 知行合一")
    elif not tags:
        tags.append("均衡成长")
    return tags, verdict


def compute_pet_strength(stats: dict[str, Any] | None) -> dict[str, Any]:
    """计算五维战力雷达、综合战力与反差诊断标签（与 XP/等级独立）。"""
    data = stats if isinstance(stats, dict) else {}
    offense, return_pct, eff_ret, recent_ret = _score_offense(data)
    defense = _score_defense(data)
    discipline, closed_trades, safe_pf = _score_discipline(data)
    sharpness = _score_sharpness(data)
    diligence = _score_diligence(data)

    radar = {
        "offense": offense,
        "defense": defense,
        "discipline": discipline,
        "sharpness": sharpness,
        "diligence": diligence,
    }
    overall_score = round(
        _clamp(0.25 * offense + 0.25 * defense + 0.25 * discipline + 0.15 * sharpness + 0.10 * diligence),
        1,
    )
    tags, verdict = diagnose_pet_contrast(
        radar,
        return_pct=return_pct,
        recent_return_pct=recent_ret,
        eff_return_pct=eff_ret,
        closed_trades=closed_trades,
    )
    return {
        "radar": radar,
        "dimensions": [
            {"key": "offense", "label": "进攻", "score": offense},
            {"key": "defense", "label": "防守", "score": defense},
            {"key": "discipline", "label": "纪律", "score": discipline},
            {"key": "sharpness", "label": "敏锐", "score": sharpness},
            {"key": "diligence", "label": "勤奋", "score": diligence},
        ],
        "overall_score": overall_score,
        "tags": tags,
        "verdict": verdict,
        "meta": {
            "closed_trades": closed_trades,
            "profit_factor_safe": safe_pf,
            "small_sample": closed_trades < int(SMALL_SAMPLE_K),
            "return_pct": round(return_pct, 2),
        },
    }


def compute_pet_profile(stats: dict[str, Any] | None) -> dict[str, Any]:
    """一键聚合 XP/等级 与 五维战力雷达，返回完整纯计算档案。"""
    return {
        "xp_level": compute_pet_xp_level(stats),
        "strength": compute_pet_strength(stats),
    }
