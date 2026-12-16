# -*- coding: utf-8 -*-
"""AMV 三件套（regime / breadth / position_cap）与全 A 880008 导出器（纯标准库）。"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any, Sequence

from .core import is_bj
from .store import _atomic_write_json, _now_iso as _store_now_iso, _read_json_optional, _ro_connect
from app.lib.amv_regime import compute_regime, sma

_REGIME_BASE = {("多", True): 90.0, ("多", False): 80.0, ("空", True): 20.0, ("空", False): 30.0}
_now_iso = lambda: _store_now_iso(sep=" ")
_r2 = lambda v: None if v is None else round(float(v), 2)


def export_amv_regime(amv_db: Path, panel_dir: Path, *, asof: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """从 `amv_board.db::daily_total` 计算大盘双轨状态并写入 `amv_regime_latest.json`。"""
    if not amv_db.is_file():
        raise FileNotFoundError(f"amv_board.db 不存在：{amv_db}")
    with closing(_ro_connect(amv_db)) as con:
        sql = "SELECT date, total FROM daily_total" + (" WHERE date <= ?" if asof else "") + " ORDER BY date"
        rows = con.execute(sql, (asof,) if asof else ()).fetchall()
    if not rows:
        raise RuntimeError(f"daily_total 为空：{amv_db}")

    dates, amv_yi = [str(r[0]) for r in rows], [float(r[1]) / 1e8 for r in rows]
    reg = compute_regime(dates, amv_yi)
    i = len(dates) - 1
    payload = {
        "date": dates[i], "state": reg["state"][i], "resonance": bool(reg["mark"][i] == "共振"),
        "ma10": _r2(reg["ma"][i]), "pct": None if reg["pct"][i] is None else round(float(reg["pct"][i]) * 100.0, 2),
        "amv": round(amv_yi[i], 2),
        "last_switch": reg["switches"][-1] if reg["switches"] else None,
        "recent_switches": list(reg["switches"][-6:]),
        "caliber": "AMV 双轨多空判定（MA10 + pct±4%/−2.3%；共振当天/单轨第二个）· 开源版 v9",
        "source": "data/amv_board.db::daily_total", "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "amv_regime_latest.json", payload)
    return payload


def export_amv_breadth(
    amv_db: Path, panel_dir: Path, *,
    asof: str | None = None, series_days: int = 90, ma_n: int = 10, dry_run: bool = False,
) -> dict[str, Any]:
    """基于 `amv_board.db::stock_amv` 计算全市场与各板块 AMV > MA10 广度。"""
    if not amv_db.is_file():
        raise FileNotFoundError(f"amv_board.db 不存在：{amv_db}")
    with closing(_ro_connect(amv_db)) as con:
        sql = "SELECT DISTINCT date FROM stock_amv" + (" WHERE date <= ?" if asof else "") + " ORDER BY date"
        all_dates = [str(r[0]) for r in con.execute(sql, (asof,) if asof else ())]
        if not all_dates:
            raise RuntimeError(f"stock_amv 为空：{amv_db}")

        win_dates = all_dates[-max(int(series_days) + int(ma_n) + 5, int(ma_n) + 2):]
        start_d, end_d = win_dates[0], win_dates[-1]
        per_stock: dict[str, list[tuple[str, float]]] = {}
        for d, stk, amv in con.execute("SELECT date, stock, amv FROM stock_amv WHERE date >= ? AND date <= ? ORDER BY date", (start_d, end_d)):
            if amv is not None and not is_bj(str(stk)):
                per_stock.setdefault(str(stk), []).append((str(d), float(amv)))

        sector_series: dict[tuple[str, str], tuple[str, list[str], list[float]]] = {}
        for d, lvl, code, name, amv in con.execute(
            "SELECT date, level, code, name, amv FROM sector_daily WHERE date >= ? AND date <= ? ORDER BY date", (start_d, end_d)
        ):
            item = sector_series.setdefault((str(lvl), str(code)), (str(name), [], []))
            item[1].append(str(d))
            item[2].append(float(amv))

    multi_by, valid_by = {d: 0 for d in win_dates}, {d: 0 for d in win_dates}
    for seq in per_stock.values():
        if len(seq) < ma_n:
            continue
        run_sum = 0.0
        for idx, (d, v) in enumerate(seq):
            run_sum += v - (seq[idx - ma_n][1] if idx >= ma_n else 0.0)
            if idx >= ma_n - 1:
                valid_by[d] = valid_by.get(d, 0) + 1
                if v > run_sum / float(ma_n):
                    multi_by[d] = multi_by.get(d, 0) + 1

    market_series = [
        {"date": d, "multi": (m := multi_by.get(d, 0)), "valid": (v := valid_by.get(d, 0)), "ratio": round(m / v, 4) if v > 0 else None}
        for d in win_dates[-int(series_days):]
    ]
    latest = market_series[-1] if market_series else {"date": end_d, "multi": 0, "valid": 0, "ratio": None}

    sectors_summary: dict[str, dict[str, Any]] = {}
    for (lvl, _), (_, d_list, a_list) in sector_series.items():
        if d_list and d_list[-1] == end_d and len(a_list) >= ma_n:
            st = sectors_summary.setdefault(lvl, {"multi": 0, "valid": 0})
            st["valid"] += 1
            st["multi"] += int(a_list[-1] > sum(a_list[-ma_n:]) / float(ma_n))
    for st in sectors_summary.values():
        st["ratio"] = round(st["multi"] / st["valid"], 4) if st["valid"] > 0 else None

    payload = {
        "date": end_d, "ma_n": ma_n, "market": {**latest, "series": market_series}, "sectors": sectors_summary,
        "caliber": f"全市场非北交所个股 AMV > MA{ma_n} 家数占比（开源版 v9）",
        "source": "data/amv_board.db::stock_amv", "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "amv_breadth_latest.json", payload)
    return payload


def export_position_cap(panel_dir: Path, *, total_asset: float = 0.0, asof: str | None = None, dry_run: bool = False) -> dict[str, Any]:
    """基于 `amv_regime_latest.json` + 可选广度/恐慌文件生成动态仓位上限。"""
    regime = _read_json_optional(panel_dir / "amv_regime_latest.json")
    breadth = _read_json_optional(panel_dir / "amv_breadth_latest.json")
    panic = _read_json_optional(panel_dir / "panic_breadth.json")

    degraded, warnings, factors = False, [], []
    add = lambda name, delta, detail: (factors.append({"name": name, "delta_pct": delta, "detail": detail}), delta)[1]

    trade_date, state, resonance = asof, None, False
    if regime and regime.get("date"):
        trade_date, state, resonance = trade_date or str(regime["date"]), regime.get("state"), bool(regime.get("resonance"))
    else:
        degraded = True
        warnings.append("缺少 amv_regime_latest.json，回退中性基础仓位 50%")

    if (state, resonance) in _REGIME_BASE:
        base_pct = _REGIME_BASE[(state, resonance)]
        add("AMV多空", 0.0, f"{'多头' if state == '多' else '空头'}{'共振' if resonance else ''} -> 基础 {int(base_pct)}%")
    else:
        base_pct, degraded = 50.0, True
        if regime is not None:
            warnings.append("AMV 双轨处于预热期（未确认多/空），暂取中性基础仓位 50%")
        add("AMV多空", 0.0, "未确认 -> 中性基础 50%")

    final_pct = base_pct
    mk_ratio = ((breadth or {}).get("market") or {}).get("ratio")
    if mk_ratio is None:
        add("多头广度", 0.0, "未提供，跳过")
    else:
        rv = float(mk_ratio)
        d_b, msg_b = (-10.0, f"广度 {rv * 100:.1f}% < 25%，降仓 10%") if rv < 0.25 else (
            (5.0, f"广度 {rv * 100:.1f}% > 70% 且多头，上调 5%") if (rv > 0.70 and state == "多") else (0.0, f"广度 {rv * 100:.1f}%（中性区间）")
        )
        final_pct += add("多头广度", d_b, msg_b)

    cand = (panic.get("latest") if isinstance(panic.get("latest"), dict) else (panic["series"][-1] if isinstance(panic.get("series"), list) and panic["series"] else None)) if panic else None
    if isinstance(cand, dict) and cand.get("score") is not None:
        pv = float(cand["score"])
        d_p, msg_p = (0.0, f"恐慌 {pv:.1f} < 10（冰点区，不额外降仓）") if pv < 10.0 else (
            (-5.0, f"恐慌 {pv:.1f} > 80（偏热，降仓 5%）") if pv > 80.0 else (0.0, f"恐慌 {pv:.1f}（常态区）")
        )
        final_pct += add("恐慌广度", d_p, msg_p)

    final_pct, asset_val = max(0.0, min(100.0, round(final_pct, 1))), float(total_asset or 0.0)
    payload = {
        "trade_date": trade_date or datetime.now().strftime("%Y-%m-%d"),
        "regime": state, "resonance": resonance, "base_pct": round(base_pct, 1), "final_pct": final_pct,
        "total_asset": round(asset_val, 2) if asset_val > 0.0 else None,
        "cap_amount": round(asset_val * final_pct / 100.0, 2) if asset_val > 0.0 else None,
        "factors": factors, "degraded": degraded, "warning": "；".join(warnings) if warnings else None,
        "note": "开源版 AMV 仓位闸门（基于 AMV 双轨多空 + 广度/恐慌透明调节）", "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "position_cap_latest.json", payload)
    return payload


def _bar(d: str, o: Any, h: Any, l: Any, c: float, amt: Any) -> dict[str, Any]:
    return {"date": d, "open": float(o or c), "high": float(h or c), "low": float(l or c), "close": c, "amount": float(amt or 0.0)}


def _load_880008_from_json(paths: Sequence[Path]) -> list[dict[str, Any]]:
    for p in paths:
        doc = _read_json_optional(p)
        rows = (doc.get("series") or doc.get("bars") or doc.get("data")) if doc else None
        if not isinstance(rows, list):
            continue
        out = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            d, c = str(r.get("date") or r.get("trade_date") or "").strip(), r.get("close")
            if d and c is not None and float(c) > 0:
                if len(d) == 8 and d.isdigit():
                    d = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
                out.append(_bar(d, r.get("open"), r.get("high"), r.get("low"), float(c), r.get("amount")))
        if out:
            return sorted(out, key=lambda x: x["date"])
    return []


def _fetch_880008_eltdx(days: int = 120) -> list[dict[str, Any]]:
    from eltdx import Client  # noqa: PLC0415

    client = Client(timeout=15)
    try:
        bars = list(getattr(client.bars.get(["sh880008"], period="day", count=days).get("sh880008"), "bars", None) or [])
        out = []
        for b in bars:
            if (c := float(getattr(b, "close", 0.0) or 0.0)) <= 0:
                continue
            t = getattr(b, "time", None)
            d = t.date().strftime("%Y-%m-%d") if hasattr(t, "date") else str(t)[:10]
            out.append(_bar(d, getattr(b, "open", c), getattr(b, "high", c), getattr(b, "low", c), c, getattr(b, "amount", 0.0)))
        return sorted(out, key=lambda x: x["date"])
    finally:
        if callable(close_fn := getattr(client, "close", None)):
            try:
                close_fn()
            except Exception:  # noqa: BLE001
                pass


def export_all_a_880008(
    panel_dir: Path, *, data_dir: Path | None = None, asof: str | None = None,
    bars: Sequence[dict[str, Any]] | None = None, days: int = 120, dry_run: bool = False,
) -> dict[str, Any]:
    """导出全 A 指数（sh880008）日线快照 `all_a_latest.json`。"""
    if bars is not None:
        series, source_label = [dict(x) for x in bars], "injected"
    else:
        cands = [panel_dir / "index_880008_series.json"] + ([data_dir / "index_880008_series.json"] if data_dir else [])
        series = _load_880008_from_json(cands)
        source_label = "index_880008_series.json" if series else "eltdx:sh880008"
        if not series:
            series = _fetch_880008_eltdx(days=days)

    if asof:
        series = [x for x in series if str(x["date"]) <= asof]
    if not series:
        raise RuntimeError("全 A 880008 无可用日线数据")

    series.sort(key=lambda x: str(x["date"]))
    closes = [float(x["close"]) for x in series]
    ma10, ma20, ma60 = sma(closes, 10), sma(closes, 20), sma(closes, 60)
    i = len(series) - 1
    pct_at = lambda k: round((closes[k] / closes[k - 1] - 1.0) * 100.0, 2) if k >= 1 and closes[k - 1] > 0 else None
    out_series = [
        {"date": series[k]["date"], "close": round(closes[k], 2), "pct": pct_at(k), "ma10": _r2(ma10[k]), "ma20": _r2(ma20[k]), "amount": round(float(series[k].get("amount") or 0.0), 0)}
        for k in range(max(0, len(series) - 60), len(series))
    ]
    payload = {
        "code": "880008", "name": "全A等权(880008)", "date": series[i]["date"], "close": round(closes[i], 2),
        "pct": pct_at(i), "ma10": _r2(ma10[i]), "ma20": _r2(ma20[i]), "ma60": _r2(ma60[i]),
        "state": None if ma10[i] is None else ("多" if closes[i] > ma10[i] else "空"),
        "series": out_series, "source": source_label, "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "all_a_latest.json", payload)
    return payload
