# -*- coding: utf-8 -*-
"""AMV 三件套与全 A 880008 导出器（纯 Python 标准库）。

产物清单（全部落 `{panel_dir}`）：
  1. `amv_regime_latest.json`  : 大盘 AMV 双轨多空状态（调用 `app/lib/amv_regime.py::compute_regime`，单位=亿元）
  2. `amv_breadth_latest.json` : 个股 AMV > MA10 占比（全市场 + L2/CONCEPT/INDEX 各板块）
  3. `position_cap_latest.json`: 动态仓位上限（基于 AMV regime + 广度/恐慌降级链）
  4. `all_a_latest.json`       : 全 A 等权指数 `sh880008` 日线快照与多空状态（独立可用，支持本地 series 或 eltdx）
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .core import is_bj

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.lib.amv_regime import compute_regime, sma  # noqa: E402


def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _ro_connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)


def _read_json_optional(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- 1. amv_regime_latest.json
def export_amv_regime(
    amv_db: Path,
    panel_dir: Path,
    *,
    asof: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """从 `amv_board.db::daily_total` 计算大盘双轨状态并写入 `amv_regime_latest.json`。

    `amv` 与 `ma10` 统一折算为**亿元**（`total / 1e8`），与 `app/lib/amv_regime.py` 完全一致。
    """
    if not amv_db.is_file():
        raise FileNotFoundError(f"amv_board.db 不存在：{amv_db}")
    con = _ro_connect(amv_db)
    try:
        if asof:
            rows = con.execute(
                "SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date", (asof,)
            ).fetchall()
        else:
            rows = con.execute("SELECT date, total FROM daily_total ORDER BY date").fetchall()
    finally:
        con.close()

    if not rows:
        raise RuntimeError(f"daily_total 为空：{amv_db}")

    dates = [str(r[0]) for r in rows]
    amv_yi = [float(r[1]) / 1e8 for r in rows]
    reg = compute_regime(dates, amv_yi)
    i = len(dates) - 1
    sw = reg["switches"][-1] if reg["switches"] else None
    recent = list(reg["switches"][-6:])

    payload: Dict[str, Any] = {
        "date": dates[i],
        "state": reg["state"][i],
        "resonance": bool(reg["mark"][i] == "共振"),
        "ma10": None if reg["ma"][i] is None else round(float(reg["ma"][i]), 2),
        "pct": None if reg["pct"][i] is None else round(float(reg["pct"][i]) * 100.0, 2),
        "amv": round(amv_yi[i], 2),
        "last_switch": sw,
        "recent_switches": recent,
        "caliber": "AMV 双轨多空判定（MA10 + pct±4%/−2.3%；共振当天/单轨第二个）· 开源版 v9",
        "source": "data/amv_board.db::daily_total",
        "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "amv_regime_latest.json", payload)
    return payload


# ---------------------------------------------------------------- 2. amv_breadth_latest.json
def export_amv_breadth(
    amv_db: Path,
    panel_dir: Path,
    *,
    asof: Optional[str] = None,
    series_days: int = 90,
    ma_n: int = 10,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """基于 `amv_board.db::stock_amv` 计算全市场与各板块 AMV > MA10 广度（纯标准库）。"""
    if not amv_db.is_file():
        raise FileNotFoundError(f"amv_board.db 不存在：{amv_db}")
    con = _ro_connect(amv_db)
    try:
        if asof:
            all_dates = [
                str(r[0])
                for r in con.execute(
                    "SELECT DISTINCT date FROM stock_amv WHERE date <= ? ORDER BY date", (asof,)
                )
            ]
        else:
            all_dates = [
                str(r[0])
                for r in con.execute("SELECT DISTINCT date FROM stock_amv ORDER BY date")
            ]
        if not all_dates:
            raise RuntimeError(f"stock_amv 为空：{amv_db}")

        # 仅需拉取 (series_days + ma_n + 5) 个交易日的 stock_amv
        keep_n = max(int(series_days) + int(ma_n) + 5, int(ma_n) + 2)
        win_dates = all_dates[-keep_n:]
        start_d = win_dates[0]
        end_d = win_dates[-1]

        # 按个股聚合有效（非 NULL）序列，再滚动算 MA10
        per_stock: Dict[str, List[Tuple[str, float]]] = {}
        for d, stk, amv in con.execute(
            "SELECT date, stock, amv FROM stock_amv WHERE date >= ? AND date <= ? ORDER BY date",
            (start_d, end_d),
        ):
            if amv is None:
                continue
            s = str(stk)
            if is_bj(s):
                continue
            per_stock.setdefault(s, []).append((str(d), float(amv)))

        # 板块广度：读 sector_daily 的 L2/CONCEPT/INDEX 序列，算板块级 MA10 多头占比
        sector_series: Dict[Tuple[str, str], Tuple[str, List[str], List[float]]] = {}
        for d, lvl, code, name, amv in con.execute(
            "SELECT date, level, code, name, amv FROM sector_daily "
            "WHERE date >= ? AND date <= ? ORDER BY date",
            (start_d, end_d),
        ):
            key = (str(lvl), str(code))
            item = sector_series.get(key)
            if item is None:
                sector_series[key] = (str(name), [str(d)], [float(amv)])
            else:
                item[1].append(str(d))
                item[2].append(float(amv))
    finally:
        con.close()

    # 逐日统计全市场个股 AMV > MA10
    multi_by_date: Dict[str, int] = {d: 0 for d in win_dates}
    valid_by_date: Dict[str, int] = {d: 0 for d in win_dates}
    for _stk, seq in per_stock.items():
        if len(seq) < ma_n:
            continue
        run_sum = 0.0
        for idx, (d, v) in enumerate(seq):
            run_sum += v
            if idx >= ma_n:
                run_sum -= seq[idx - ma_n][1]
            if idx >= ma_n - 1:
                ma = run_sum / float(ma_n)
                valid_by_date[d] = valid_by_date.get(d, 0) + 1
                if v > ma:
                    multi_by_date[d] = multi_by_date.get(d, 0) + 1

    tail_dates = win_dates[-int(series_days):]
    market_series: List[Dict[str, Any]] = []
    for d in tail_dates:
        v_cnt = valid_by_date.get(d, 0)
        m_cnt = multi_by_date.get(d, 0)
        ratio = round(m_cnt / v_cnt, 4) if v_cnt > 0 else None
        market_series.append({
            "date": d,
            "multi": m_cnt,
            "valid": v_cnt,
            "ratio": ratio,
        })

    latest_point = market_series[-1] if market_series else {"date": end_d, "multi": 0, "valid": 0, "ratio": None}

    # 板块级多头统计（按层级）
    sectors_summary: Dict[str, Dict[str, Any]] = {}
    for (lvl, _code), (_name, d_list, a_list) in sector_series.items():
        if not d_list or d_list[-1] != end_d or len(a_list) < ma_n:
            continue
        ma = sum(a_list[-ma_n:]) / float(ma_n)
        st = sectors_summary.setdefault(lvl, {"multi": 0, "valid": 0})
        st["valid"] += 1
        if a_list[-1] > ma:
            st["multi"] += 1
    for lvl, st in sectors_summary.items():
        st["ratio"] = round(st["multi"] / st["valid"], 4) if st["valid"] > 0 else None

    payload: Dict[str, Any] = {
        "date": end_d,
        "ma_n": ma_n,
        "market": {
            "date": latest_point["date"],
            "multi": latest_point["multi"],
            "valid": latest_point["valid"],
            "ratio": latest_point["ratio"],
            "series": market_series,
        },
        "sectors": sectors_summary,
        "caliber": f"全市场非北交所个股 AMV > MA{ma_n} 家数占比（开源版 v9）",
        "source": "data/amv_board.db::stock_amv",
        "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "amv_breadth_latest.json", payload)
    return payload


# ---------------------------------------------------------------- 3. position_cap_latest.json
def export_position_cap(
    panel_dir: Path,
    *,
    total_asset: float = 0.0,
    asof: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """基于 `amv_regime_latest.json` + 可选 `amv_breadth_latest.json` / `panic_breadth.json`
    生成动态仓位上限 `position_cap_latest.json`。

    规则透明、支持优雅降级：
      - 基础仓位（base_pct）：
          * AMV 多头共振：90%
          * AMV 多头：80%
          * AMV 空头共振：20%
          * AMV 空头：30%
          * 缺 regime / 预热未确认：50%（标 `degraded=True`）
      - 广度调节（若有 `amv_breadth_latest.json`）：
          * 广度 ratio < 0.25：−10%（弱广度降温）
          * 广度 ratio > 0.70 且多头：+5%（强广度确认）
      - 恐慌广度调节（若有 `panic_breadth.json`）：
          * 冰点（panic < 10）：标注「冰点观察，不追杀」，保持不额外下压
          * 过热（panic > 80）：−5%
      - 最终仓位裁剪至 `[0, 100]`。
    """
    regime = _read_json_optional(panel_dir / "amv_regime_latest.json")
    breadth = _read_json_optional(panel_dir / "amv_breadth_latest.json")
    panic = _read_json_optional(panel_dir / "panic_breadth.json")

    degraded = False
    warnings: List[str] = []
    factors: List[Dict[str, Any]] = []

    trade_date = asof
    state: Optional[str] = None
    resonance = False

    if regime and regime.get("date"):
        trade_date = trade_date or str(regime["date"])
        state = regime.get("state")
        resonance = bool(regime.get("resonance"))
    else:
        degraded = True
        warnings.append("缺少 amv_regime_latest.json，回退中性基础仓位 50%")

    if state == "多":
        base_pct = 90.0 if resonance else 80.0
        factors.append({"name": "AMV多空", "delta_pct": 0.0, "detail": f"多头{'共振' if resonance else ''} -> 基础 {int(base_pct)}%"})
    elif state == "空":
        base_pct = 20.0 if resonance else 30.0
        factors.append({"name": "AMV多空", "delta_pct": 0.0, "detail": f"空头{'共振' if resonance else ''} -> 基础 {int(base_pct)}%"})
    else:
        base_pct = 50.0
        degraded = True
        if regime is not None:
            warnings.append("AMV 双轨处于预热期（未确认多/空），暂取中性基础仓位 50%")
        factors.append({"name": "AMV多空", "delta_pct": 0.0, "detail": "未确认 -> 中性基础 50%"})

    final_pct = base_pct

    # 广度因子
    mk_ratio = ((breadth or {}).get("market") or {}).get("ratio")
    if mk_ratio is not None:
        r_val = float(mk_ratio)
        if r_val < 0.25:
            final_pct -= 10.0
            factors.append({"name": "多头广度", "delta_pct": -10.0, "detail": f"广度 {r_val * 100:.1f}% < 25%，降仓 10%"})
        elif r_val > 0.70 and state == "多":
            final_pct += 5.0
            factors.append({"name": "多头广度", "delta_pct": 5.0, "detail": f"广度 {r_val * 100:.1f}% > 70% 且多头，上调 5%"})
        else:
            factors.append({"name": "多头广度", "delta_pct": 0.0, "detail": f"广度 {r_val * 100:.1f}%（中性区间）"})
    else:
        factors.append({"name": "多头广度", "delta_pct": 0.0, "detail": "未提供，跳过"})

    # 恐慌广度因子
    panic_val: Optional[float] = None
    if panic:
        latest_p = panic.get("latest")
        if isinstance(latest_p, dict) and latest_p.get("score") is not None:
            panic_val = float(latest_p["score"])
        elif isinstance(panic.get("series"), list) and panic["series"]:
            last_row = panic["series"][-1]
            if isinstance(last_row, dict) and last_row.get("score") is not None:
                panic_val = float(last_row["score"])
    if panic_val is not None:
        if panic_val < 10.0:
            factors.append({"name": "恐慌广度", "delta_pct": 0.0, "detail": f"恐慌 {panic_val:.1f} < 10（冰点区，不额外降仓）"})
        elif panic_val > 80.0:
            final_pct -= 5.0
            factors.append({"name": "恐慌广度", "delta_pct": -5.0, "detail": f"恐慌 {panic_val:.1f} > 80（偏热，降仓 5%）"})
        else:
            factors.append({"name": "恐慌广度", "delta_pct": 0.0, "detail": f"恐慌 {panic_val:.1f}（常态区）"})

    final_pct = max(0.0, min(100.0, round(final_pct, 1)))
    asset_val = float(total_asset or 0.0)
    cap_amount = round(asset_val * final_pct / 100.0, 2) if asset_val > 0.0 else None

    payload: Dict[str, Any] = {
        "trade_date": trade_date or datetime.now().strftime("%Y-%m-%d"),
        "regime": state,
        "resonance": resonance,
        "base_pct": round(base_pct, 1),
        "final_pct": final_pct,
        "total_asset": round(asset_val, 2) if asset_val > 0.0 else None,
        "cap_amount": cap_amount,
        "factors": factors,
        "degraded": degraded,
        "warning": "；".join(warnings) if warnings else None,
        "note": "开源版 AMV 仓位闸门（基于 AMV 双轨多空 + 广度/恐慌透明调节）",
        "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "position_cap_latest.json", payload)
    return payload


# ---------------------------------------------------------------- 4. all_a_latest.json (sh880008)
def _load_880008_from_json(paths: Sequence[Path]) -> List[Dict[str, Any]]:
    for p in paths:
        doc = _read_json_optional(p)
        if not doc:
            continue
        rows = doc.get("series") or doc.get("bars") or doc.get("data")
        if isinstance(rows, list) and rows:
            out: List[Dict[str, Any]] = []
            for r in rows:
                if not isinstance(r, dict):
                    continue
                d = str(r.get("date") or r.get("trade_date") or "").strip()
                c = r.get("close")
                if d and c is not None and float(c) > 0:
                    if len(d) == 8 and d.isdigit():
                        d = f"{d[:4]}-{d[4:6]}-{d[6:8]}"
                    out.append({
                        "date": d,
                        "open": float(r.get("open") or c),
                        "high": float(r.get("high") or c),
                        "low": float(r.get("low") or c),
                        "close": float(c),
                        "amount": float(r.get("amount") or 0.0),
                    })
            if out:
                out.sort(key=lambda x: x["date"])
                return out
    return []


def _fetch_880008_eltdx(days: int = 120) -> List[Dict[str, Any]]:
    from eltdx import Client  # noqa: PLC0415

    client = Client(timeout=15)
    try:
        raw = client.bars.get(["sh880008"], period="day", count=days)
        page = raw.get("sh880008")
        bars = list(getattr(page, "bars", None) or [])
        out: List[Dict[str, Any]] = []
        for b in bars:
            t = getattr(b, "time", None)
            d = t.date().strftime("%Y-%m-%d") if hasattr(t, "date") else str(t)[:10]
            c = float(getattr(b, "close", 0.0) or 0.0)
            if c <= 0:
                continue
            out.append({
                "date": d,
                "open": float(getattr(b, "open", c) or c),
                "high": float(getattr(b, "high", c) or c),
                "low": float(getattr(b, "low", c) or c),
                "close": c,
                "amount": float(getattr(b, "amount", 0.0) or 0.0),
            })
        out.sort(key=lambda x: x["date"])
        return out
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:  # noqa: BLE001
                pass


def export_all_a_880008(
    panel_dir: Path,
    *,
    data_dir: Optional[Path] = None,
    asof: Optional[str] = None,
    bars: Optional[Sequence[Dict[str, Any]]] = None,
    days: int = 120,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """导出全 A 指数（sh880008）日线快照 `all_a_latest.json`。

    数据优先级：显式传入 `bars` -> 本地 `index_880008_series.json` -> `eltdx` 实时拉取 `sh880008`。
    """
    source_label = "injected"
    if bars is not None:
        series = [dict(x) for x in bars]
    else:
        candidates = [panel_dir / "index_880008_series.json"]
        if data_dir:
            candidates.append(data_dir / "index_880008_series.json")
        series = _load_880008_from_json(candidates)
        if series:
            source_label = "index_880008_series.json"
        else:
            series = _fetch_880008_eltdx(days=days)
            source_label = "eltdx:sh880008"

    if asof:
        series = [x for x in series if str(x["date"]) <= asof]
    if not series:
        raise RuntimeError("全 A 880008 无可用日线数据")

    series.sort(key=lambda x: str(x["date"]))
    closes = [float(x["close"]) for x in series]
    ma10 = sma(closes, 10)
    ma20 = sma(closes, 20)
    ma60 = sma(closes, 60)

    i = len(series) - 1
    last = series[i]
    prev_close = closes[i - 1] if i >= 1 and closes[i - 1] > 0 else None
    pct = round((closes[i] / prev_close - 1.0) * 100.0, 2) if prev_close else None

    state: Optional[str] = None
    if ma10[i] is not None:
        state = "多" if closes[i] > ma10[i] else "空"

    tail_start = max(0, len(series) - 60)
    out_series: List[Dict[str, Any]] = []
    for k in range(tail_start, len(series)):
        r = series[k]
        p_c = closes[k - 1] if k >= 1 and closes[k - 1] > 0 else None
        out_series.append({
            "date": r["date"],
            "close": round(closes[k], 2),
            "pct": round((closes[k] / p_c - 1.0) * 100.0, 2) if p_c else None,
            "ma10": None if ma10[k] is None else round(float(ma10[k]), 2),
            "ma20": None if ma20[k] is None else round(float(ma20[k]), 2),
            "amount": round(float(r.get("amount") or 0.0), 0),
        })

    payload: Dict[str, Any] = {
        "code": "880008",
        "name": "全A等权(880008)",
        "date": last["date"],
        "close": round(closes[i], 2),
        "pct": pct,
        "ma10": None if ma10[i] is None else round(float(ma10[i]), 2),
        "ma20": None if ma20[i] is None else round(float(ma20[i]), 2),
        "ma60": None if ma60[i] is None else round(float(ma60[i]), 2),
        "state": state,
        "series": out_series,
        "source": source_label,
        "generated_at": _now_iso(),
    }
    if not dry_run:
        _atomic_write_json(panel_dir / "all_a_latest.json", payload)
    return payload
