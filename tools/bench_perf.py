# -*- coding: utf-8 -*-
"""tools/bench_perf.py · panel-v2 可复现性能基准套件（真实实测，零估算）。

覆盖 6 大热点域：
1. arch_guard.scan_all_plugins()（冷缓存 vs 热缓存）
2. create_app() 暖启动耗时
3. test_single_source.scan() 全仓扫描耗时
4. app/shared/ashare_matching.py 高频撮合（五档 VWAP / 涨跌停 / 费用 / 历史 Bar，2,000 次迭代）
5. app/plugins/paper/ 250 笔混合挂/撤/成/补撮合压测
6. sector / score / kline 纯计算内核（只读基准）

用法：
  python tools/bench_perf.py
  python tools/bench_perf.py --json
  python tools/bench_perf.py --save <path.json>
"""
from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _time_ms(fn: Callable[[], Any], repeats: int = 1, warmup: int = 0) -> dict[str, Any]:
    for _ in range(warmup):
        fn()
    samples: list[float] = []
    last_res = None
    for _ in range(repeats):
        t0 = time.perf_counter()
        last_res = fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return {
        "median_ms": round(statistics.median(samples), 3),
        "min_ms": round(min(samples), 3),
        "max_ms": round(max(samples), 3),
        "repeats": repeats,
        "meta": last_res if isinstance(last_res, dict) else {},
    }


def bench_arch_guard() -> dict[str, Any]:
    from app.core import arch_guard

    def _uncached() -> dict[str, Any]:
        with arch_guard._AST_SCAN_LOCK:
            arch_guard._AST_SCAN_CACHE.clear()
            arch_guard._MANIFEST_META_CACHE.clear()
        hits = arch_guard.scan_all_plugins(ROOT)
        return {"hits": len(hits)}

    def _cached() -> dict[str, Any]:
        hits = arch_guard.scan_all_plugins(ROOT)
        return {"hits": len(hits)}

    uncached = _time_ms(_uncached, repeats=3)
    cached = _time_ms(_cached, repeats=10, warmup=1)
    ratio = round(uncached["median_ms"] / max(cached["median_ms"], 1e-6), 2)
    return {
        "uncached": uncached,
        "cached": cached,
        "cache_speedup_x": ratio,
    }


def bench_create_app() -> dict[str, Any]:
    from app.core.main import create_app

    def _run() -> dict[str, Any]:
        app = create_app()
        return {"routes": len(app.routes)}

    return _time_ms(_run, repeats=3, warmup=1)


def bench_single_source() -> dict[str, Any]:
    from app.tests import test_single_source as tss

    def _run() -> dict[str, Any]:
        hits = tss.scan()
        return {"hits": len(hits)}

    return _time_ms(_run, repeats=2)


def bench_ashare_matching(n_iter: int = 2000) -> dict[str, Any]:
    from app.shared import ashare_matching as am

    quote_flat = {
        "last": 10.02, "prev_close": 10.00, "limit_up": 11.00, "limit_down": 9.00,
        "ask1_p": 10.02, "ask1_v": 2, "ask2_p": 10.03, "ask2_v": 3,
        "ask3_p": 10.04, "ask3_v": 5, "ask4_p": 10.05, "ask4_v": 8,
        "ask5_p": 10.06, "ask5_v": 10,
        "bid1_p": 10.01, "bid1_v": 4, "bid2_p": 10.00, "bid2_v": 6,
        "bid3_p": 9.99, "bid3_v": 8, "bid4_p": 9.98, "bid4_v": 10,
        "bid5_p": 9.97, "bid5_v": 12,
        "fresh": True,
    }
    quote_struct = {
        "last": 134.18, "pre_close": 138.02, "limit_up": 165.62, "limit_down": 110.42,
        "asks": [
            {"price": 134.20, "vol": 2}, {"price": 134.25, "vol": 3},
            {"price": 134.30, "vol": 5}, {"price": 134.35, "vol": 8},
            {"price": 134.40, "vol": 10},
        ],
        "bids": [
            {"price": 134.16, "vol": 3}, {"price": 134.10, "vol": 5},
            {"price": 134.05, "vol": 7}, {"price": 134.00, "vol": 9},
            {"price": 133.95, "vol": 12},
        ],
        "fresh": True,
    }
    bar = {
        "open": 10.00, "high": 10.35, "low": 9.92, "close": 10.20,
        "volume_shares": 250000, "limit_up": 11.00, "limit_down": 9.00,
    }

    def _run_batch() -> dict[str, Any]:
        filled = 0
        for i in range(n_iter):
            q = quote_flat if (i & 1) == 0 else quote_struct
            code = "000001.SZ" if (i & 1) == 0 else "300454.SZ"
            lp = 10.05 if (i & 1) == 0 else 134.35
            res = am.match_order_book(
                "BUY", 800, order_type="limit", limit_price=lp,
                quote=q, ts_code=code, slippage_bps=2.0,
            )
            filled += res["filled_qty"]
            am.calc_limit_prices(10.00 if (i & 1) == 0 else 138.02, code)
            am.calc_fees("SELL", res["filled_qty"] * res["filled_price"], code)
            am.classify_session("10:30:15", "20261215")
            am.match_historical_bar(
                "BUY", 500, order_type="limit", limit_price=10.10,
                bar=bar, ts_code="000001.SZ",
            )
        return {"iterations": n_iter, "total_filled_qty": filled}

    out = _time_ms(_run_batch, repeats=3, warmup=1)
    out["ops_per_sec"] = round((n_iter * 5) / max(out["median_ms"] / 1000.0, 1e-9), 1)
    return out


def bench_paper_stress(n_orders: int = 250) -> dict[str, Any]:
    from app.plugins.paper.broker import PaperBroker
    from app.plugins.paper.orders import PaperOrderError, PaperOrderService

    def _run() -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="bench_paper_") as td:
            p = Path(td)
            broker = PaperBroker(state_dir=p, initial_cash=300000.0)
            svc = PaperOrderService(broker=broker, state_dir=p, session_ok=lambda: True)
            rng = random.Random(998877)
            codes = ["510300.SH", "159915.SZ", "560050.SH", "000001.SZ", "600519.SH"]
            base = {"510300.SH": 4.000, "159915.SZ": 2.500, "560050.SH": 3.000, "000001.SZ": 10.00, "600519.SH": 50.00}
            active_oids: list[str] = []
            ok_ops = 0
            for _ in range(n_orders):
                c = rng.choice(codes)
                dec = 3 if c.startswith(("51", "56", "159")) else 2
                spot = round(base[c] * (1.0 + rng.uniform(-0.015, 0.015)), dec)
                ask1 = round(spot + (0.001 if dec == 3 else 0.01), dec)
                bid1 = round(spot - (0.001 if dec == 3 else 0.01), dec)
                q = {
                    "last": spot, "pre_close": base[c],
                    "limit_up": round(base[c] * 1.1, dec), "limit_down": round(base[c] * 0.9, dec),
                    "asks": [{"price": ask1, "vol": 2000}], "bids": [{"price": bid1, "vol": 2000}],
                    "quote_time": "10:30:00", "fresh": True,
                }
                r_act = rng.random()
                try:
                    if r_act < 0.45:
                        px = round(ask1 * rng.choice([0.985, 0.992, 1.000, 1.005]), dec)
                        res = svc.place(c, "buy", rng.choice([100, 200]), price=px, order_type="limit", quote=q)
                        if res["order"]["status"] == "REPORTED":
                            active_oids.append(res["order"]["paper_order_id"])
                        ok_ops += 1
                    elif r_act < 0.70:
                        av = svc.available_qty(c)
                        if av >= 100:
                            px = round(bid1 * rng.choice([0.995, 1.000, 1.010]), dec)
                            res = svc.place(c, "sell", min(av, 100), price=px, order_type="limit", quote=q)
                            if res["order"]["status"] == "REPORTED":
                                active_oids.append(res["order"]["paper_order_id"])
                            ok_ops += 1
                    elif r_act < 0.85 and active_oids:
                        svc.cancel_order(active_oids.pop(rng.randrange(len(active_oids))))
                        ok_ops += 1
                    else:
                        svc.match_pending({c: q})
                        ok_ops += 1
                except PaperOrderError:
                    pass
            return {"orders": n_orders, "ok_ops": ok_ops, "trades": len(broker.load_trades())}

    out = _time_ms(_run, repeats=2)
    out["orders_per_sec"] = round(n_orders / max(out["median_ms"] / 1000.0, 1e-9), 1)
    return out


def bench_pure_kernels() -> dict[str, Any]:
    from app.plugins.kline import common as kline_common
    from app.plugins.score import backend as score_backend
    from app.plugins.sector import mainline as sector_mainline

    # 1. score._row_to_hint x 1000 synthetic rows
    sample_row = {
        "ts_code": "300454.SZ", "name": "深信服", "close": 134.18, "pct_chg": 2.35,
        "b1_score": 82.5, "b1_tier": "A", "b2_score": 71.0, "b2_tier": "B",
        "c_score": 68.0, "d_score": 55.0, "e_score": 61.0, "f_score": 48.0,
        "mv_yi": 560.2, "pe_ttm": 45.2, "pb": 6.1, "sector": "计算机",
        "l1": "计算机", "l2": "软件开发", "rsi6": 58.2, "j": 42.1, "vol_ratio": 1.45,
    }
    score_res = _time_ms(
        lambda: {"n": sum(1 for _ in range(1000) if score_backend._row_to_hint(sample_row))},
        repeats=3, warmup=1,
    )

    # 2. sector._copy_dict_lists x 500 iterations (10 themes each)
    raw_themes = [
        {
            "id": f"T{i}", "name": f"主线{i}",
            "l2_sectors": [{"code": f"L2_{j}", "name": f"板块{j}"} for j in range(5)],
            "core_concepts": [{"code": f"C_{j}", "name": f"概念{j}"} for j in range(5)],
            "u40_leaders": [{"ts_code": "300454.SZ", "name": "深信服"}],
            "lifecycle_counts": {"start": 2, "ferment": 3},
        }
        for i in range(10)
    ]
    copy_keys = ("l2_sectors", "core_concepts", "u40_leaders")
    sector_res = _time_ms(
        lambda: {"n": sum(1 for _ in range(500) for th in raw_themes if sector_mainline._copy_dict_lists(th, copy_keys))},
        repeats=3, warmup=1,
    )

    # 3. kline._slots + _hhmm_t x 2000
    def _kline_kernel() -> dict[str, Any]:
        total = 0
        for _ in range(200):
            total += len(kline_common._slots())
        for _ in range(2000):
            if kline_common._hhmm_t("2026-12-15 10:35:00"):
                total += 1
        return {"total": total}

    kline_res = _time_ms(_kline_kernel, repeats=3, warmup=1)
    return {
        "score_row_to_hint_1000": score_res,
        "sector_copy_macro_themes_500x10": sector_res,
        "kline_slots_hhmm": kline_res,
    }


def bench_sim_replay(n_steps: int = 200) -> dict[str, Any]:
    from app.plugins.sim import matching as sm

    def _run() -> dict[str, Any]:
        state = {
            "id": "bench_u1", "cash": 500000.0, "initial_cash": 500000.0,
            "trade_date": "20260105", "positions": {}, "trades": [],
            "equity_curve": [], "cond_orders": [], "meta": {},
        }
        rng = random.Random(42)
        px = 20.0
        fills = 0
        for i in range(n_steps):
            d8 = f"2026{(i // 20) + 1:02d}{(i % 20) + 1:02d}"
            sm.roll_to_date(state, d8)
            px = round(max(5.0, px * (1.0 + rng.uniform(-0.03, 0.03))), 2)
            bar = {
                "open": round(px * 0.995, 2), "high": round(px * 1.02, 2),
                "low": round(px * 0.98, 2), "close": px,
                "volume": 500000, "prev_close": px,
                "limit_up": round(px * 1.1, 2), "limit_down": round(px * 0.9, 2),
            }
            if i % 3 == 0:
                order = {
                    "ts_code": "000001.SZ", "side": "BUY", "qty": 200,
                    "order_type": "limit", "limit_price": round(px * 1.005, 2), "trade_date": d8,
                }
                trade, _ = sm.execute_order(state, order, bar=bar, prev_close=px)
                if trade is not None:
                    fills += 1
            elif i % 3 == 2:
                pos = state["positions"].get("000001.SZ")
                av = sm.compute_available_qty(pos, d8) if isinstance(pos, dict) else 0
                if av >= 100:
                    order = {
                        "ts_code": "000001.SZ", "side": "SELL", "qty": 100,
                        "order_type": "limit", "limit_price": round(px * 0.995, 2), "trade_date": d8,
                    }
                    trade, _ = sm.execute_order(state, order, bar=bar, prev_close=px)
                    if trade is not None:
                        fills += 1
            sm.compute_equity(state, {"000001.SZ": px})
        return {"steps": n_steps, "fills": fills}

    out = _time_ms(_run, repeats=3, warmup=1)
    out["steps_per_sec"] = round(n_steps / max(out["median_ms"] / 1000.0, 1e-9), 1)
    return out


def run_all() -> dict[str, Any]:
    return {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "python": sys.version.split()[0],
        "arch_guard": bench_arch_guard(),
        "create_app_warm": bench_create_app(),
        "test_single_source": bench_single_source(),
        "ashare_matching_2000x5": bench_ashare_matching(2000),
        "paper_stress_250": bench_paper_stress(250),
        "sim_replay_200": bench_sim_replay(200),
        "pure_kernels": bench_pure_kernels(),
    }


def _print_table(data: dict[str, Any]) -> None:
    print(f"\npanel-v2 Performance Benchmark ({data['timestamp']}, Python {data['python']})")
    print("-" * 78)
    print(f"{'Benchmark':<42} {'Median (ms)':>12} {'Min (ms)':>10} {'Extra':>12}")
    print("-" * 78)
    ag = data["arch_guard"]
    print(f"{'arch_guard.scan_all_plugins (uncached)':<42} {ag['uncached']['median_ms']:>12.2f} {ag['uncached']['min_ms']:>10.2f} {'':>12}")
    print(f"{'arch_guard.scan_all_plugins (cached)':<42} {ag['cached']['median_ms']:>12.2f} {ag['cached']['min_ms']:>10.2f} {ag['cache_speedup_x']:>10.1f}x")
    ca = data["create_app_warm"]
    print(f"{'create_app() warm':<42} {ca['median_ms']:>12.2f} {ca['min_ms']:>10.2f} {str(ca['meta'].get('routes', '')) + ' routes':>12}")
    ss = data["test_single_source"]
    print(f"{'test_single_source.scan()':<42} {ss['median_ms']:>12.2f} {ss['min_ms']:>10.2f} {str(ss['meta'].get('hits', '')) + ' hits':>12}")
    am = data["ashare_matching_2000x5"]
    print(f"{'ashare_matching (2000x5 ops)':<42} {am['median_ms']:>12.2f} {am['min_ms']:>10.2f} {am['ops_per_sec']:>9.0f}/s")
    pp = data["paper_stress_250"]
    print(f"{'paper matching stress (250 orders)':<42} {pp['median_ms']:>12.2f} {pp['min_ms']:>10.2f} {pp['orders_per_sec']:>9.1f}/s")
    sr = data["sim_replay_200"]
    print(f"{'sim replay/dojo (200 steps)':<42} {sr['median_ms']:>12.2f} {sr['min_ms']:>10.2f} {sr['steps_per_sec']:>9.0f}/s")
    pk = data["pure_kernels"]
    print(f"{'score._row_to_hint (1000 rows)':<42} {pk['score_row_to_hint_1000']['median_ms']:>12.2f} {pk['score_row_to_hint_1000']['min_ms']:>10.2f} {'read-only':>12}")
    print(f"{'sector._copy_dict_lists (500x10)':<42} {pk['sector_copy_macro_themes_500x10']['median_ms']:>12.2f} {pk['sector_copy_macro_themes_500x10']['min_ms']:>10.2f} {'read-only':>12}")
    print(f"{'kline._slots(200)+_hhmm_t(2000)':<42} {pk['kline_slots_hhmm']['median_ms']:>12.2f} {pk['kline_slots_hhmm']['min_ms']:>10.2f} {'read-only':>12}")
    print("-" * 78)


def main() -> int:
    parser = argparse.ArgumentParser(description="panel-v2 reproducible performance benchmark")
    parser.add_argument("--json", action="store_true", help="Print JSON output only")
    parser.add_argument("--save", type=str, default="", help="Save JSON results to file")
    args = parser.parse_args()

    os.environ.setdefault("PYTHONUTF8", "1")
    data = run_all()
    if args.save:
        out_path = Path(args.save)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        _print_table(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
