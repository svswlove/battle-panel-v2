# -*- coding: utf-8 -*-
"""2026-12-19 线1-B/A（panel-v2 同步版）：F4c 除权安全 v_eff 锚 + 三大窗口态 win_tag_meta。"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location("_pv2_stock_score_engine_meta", str(TOOLS / "stock_score_engine.py"))
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)


def _stub_ywl(closes):
    arr = [float(x) for x in closes]
    return arr, arr


def _dates(n: int):
    return [f"2026{(i // 22) + 1:02d}{(i % 22) + 1:02d}" for i in range(n)]


def _f4c_fixture(trigger_at: int = -2):
    n = 120
    c = np.linspace(8.0, 10.0, n)
    o, h, l = c * 0.998, c * 1.004, c * 0.997
    v, fsh = np.full(n, 1e6), np.full(n, 1e8)
    k = n + trigger_at
    o[k], c[k], h[k], l[k], v[k] = c[k - 1], c[k - 1] * 1.01, c[k - 1] * 1.045, c[k - 1] * 0.995, 2.5e6
    if k < n - 1:
        o[n - 1], c[n - 1] = c[n - 2], c[n - 2] * 1.001
        h[n - 1], l[n - 1], v[n - 1] = c[n - 1] * 1.002, c[n - 1] * 0.998, 1e6
    return o, h, l, c, v, fsh, k


def test_f4c_exright_safe_anchor_and_meta_ago1():
    o, h, l, c, v, fsh, k = _f4c_fixture(-2)
    dates = _dates(len(c))
    assert float(v[k]) / float(np.mean(v[k - 20 : k])) >= 2.0
    rec = E.compute_single_stock_v3_features(o, h, l, c, v, ywl_fn=_stub_ywl, fsh=fsh, dates=dates, code6="600001")
    assert rec["f4c_stall3d"] is True
    assert rec["win_tag_meta"] == {"f4c": {"d": "2026-06-09", "ago": 1}}

    fsh2 = fsh.copy()
    fsh2[k] = 2e8  # 送转除权：股本翻倍，v_eff 稀释后 < 2 倍 → 不触发
    rec2 = E.compute_single_stock_v3_features(o, h, l, c, v, ywl_fn=_stub_ywl, fsh=fsh2, dates=dates, code6="600001")
    assert rec2["f4c_stall3d"] is False and rec2["win_tag_meta"] == {}

    o2, h2, l2, c2, v2, fsh2b, _ = _f4c_fixture(-1)
    rec3 = E.compute_single_stock_v3_features(o2, h2, l2, c2, v2, ywl_fn=_stub_ywl, fsh=fsh2b, dates=dates, code6="600001")
    assert rec3["win_tag_meta"]["f4c"]["ago"] == 0
    assert rec3["win_tag_meta"]["f4c"]["d"] == "2026-06-10"


def test_f17_window_meta_ago1():
    n = 120
    dates = _dates(n)
    o, h, l, c = np.full(n, 10.0), np.full(n, 10.05), np.full(n, 9.95), np.full(n, 10.0)
    v, fsh = np.full(n, 1e6), np.full(n, 1e8)
    o[n - 3], c[n - 3], h[n - 3], l[n - 3] = 10.0, 10.4, 10.45, 9.98
    o[n - 2], c[n - 2], h[n - 2], l[n - 2], v[n - 2] = 10.4, 10.2, 10.42, 10.18, 1.5e6
    o[n - 1], c[n - 1], h[n - 1], l[n - 1] = 10.2, 10.1, 10.22, 10.08
    rec = E.compute_single_stock_v3_features(o, h, l, c, v, ywl_fn=_stub_ywl, fsh=fsh, dates=dates, code6="600001")
    assert rec["f17_34_yin_locked_3d"] is True
    assert rec["win_tag_meta"] == {"f17": {"d": "2026-06-09", "ago": 1}}


def test_s1_window_meta_ago_progression():
    o = np.linspace(10.0, 12.0, 160)
    c = o.copy()
    h, l = c * 1.012, c * 0.990
    v, fsh, dates = np.full(160, 2_000_000.0), np.full(160, 100_000_000.0), _dates(160)
    s1 = 135
    accel = np.linspace(float(c[s1 - 15]), float(c[s1 - 15]) * 1.48, 15)
    c[s1 - 15 : s1], o[s1 - 15 : s1] = accel, accel * 0.992
    h[s1 - 15 : s1], l[s1 - 15 : s1] = accel * 1.01, accel * 0.99
    c[s1 + 1 :] = np.linspace(float(accel[-1]) * 0.92, float(accel[-1]) * 0.96, 160 - s1 - 1)
    o[s1 + 1 :], h[s1 + 1 :], l[s1 + 1 :] = c[s1 + 1 :] * 0.995, c[s1 + 1 :] * 1.01, c[s1 + 1 :] * 0.99
    o[s1], c[s1], h[s1], l[s1], v[s1] = c[s1 - 1] * 1.01, c[s1 - 1] * 1.01 * 0.94, c[s1 - 1] * 1.01 * 1.005, c[s1 - 1] * 1.01 * 0.94 * 0.995, 6_000_000.0
    head = "2026-07-04"
    for d in (0, 1, 2, 3):
        kk = s1 + d
        rec = E.compute_single_stock_v3_features(
            o[: kk + 1], h[: kk + 1], l[: kk + 1], c[: kk + 1], v[: kk + 1],
            ywl_fn=_stub_ywl, fsh=fsh[: kk + 1], dates=dates[: kk + 1], code6="600001",
        )
        assert rec["win_tag_meta"]["s1"] == {"d": head, "ago": d}
        assert rec["is_s1_top_bear_3d"] is (d <= 2) and rec["is_s1_top_bear_5d"] is True


def test_f17_c1_60d_box_and_20cm_py3_gate_sync():
    n = 120
    o, c = np.full(n, 9.99), np.full(n, 10.0)
    h, l = np.full(n, 10.02), np.full(n, 9.97)
    v, fsh = np.full(n, 1e6), np.full(n, 1e8)
    o[n - 2], c[n - 2], h[n - 2], l[n - 2], v[n - 2] = 10.0, 10.4, 10.45, 9.98, 1.5e6
    o[n - 1], c[n - 1], h[n - 1], l[n - 1], v[n - 1] = 10.4, 10.2, 10.42, 10.18, 1.5e6
    rec = E.compute_single_stock_v3_features(o, h, l, c, v, ywl_fn=_stub_ywl, fsh=fsh, code6="600001")
    assert rec["f17_prev_is_breakout"] is True and rec["f17_34_yin_locked_3d"] is True
    assert rec["win_tag_meta"]["f17"]["ago"] == 0

    c2 = c.copy()
    c2[60] = 12.0  # 60 日箱体上方更高收盘 -> F17_C1 不得命中
    rec2 = E.compute_single_stock_v3_features(o, h, l, c2, v, ywl_fn=_stub_ywl, fsh=fsh, code6="600001")
    assert rec2["f17_prev_is_breakout"] is False and rec2["f17_34_yin_locked_3d"] is False

    for gain, hit20 in ((4.0, False), (4.8, True)):
        oo, cc = np.full(n, 9.99), np.full(n, 10.0)
        hh, ll = np.full(n, 10.02), np.full(n, 9.97)
        vv, ff = np.full(n, 1e6), np.full(n, 1e8)
        oo[n - 2], cc[n - 2] = 10.0, 10.0 * (1 + gain / 100.0)
        hh[n - 2], ll[n - 2], vv[n - 2] = cc[n - 2] * 1.004, 9.98, 1.5e6
        oo[n - 1], cc[n - 1], hh[n - 1], ll[n - 1], vv[n - 1] = cc[n - 2], cc[n - 2] * 0.98, cc[n - 2] * 1.001, cc[n - 2] * 0.97, 1.5e6
        r10 = E.compute_single_stock_v3_features(oo, hh, ll, cc, vv, ywl_fn=_stub_ywl, fsh=ff, code6="600001")
        r20 = E.compute_single_stock_v3_features(oo, hh, ll, cc, vv, ywl_fn=_stub_ywl, fsh=ff, code6="300750")
        assert r10["f17_34_yin_locked_3d"] is True and r20["f17_34_yin_locked_3d"] is hit20


def test_is_low_vol_trend_sync():
    n = 240
    v, fsh = np.full(n, 5e6), np.full(n, 1e9)
    c = np.linspace(10.0, 13.0, n)
    rec = E.compute_single_stock_v3_features(c * 0.998, c * 1.002, c * 0.997, c, v, ywl_fn=_stub_ywl, fsh=fsh, code6="601128")
    assert rec["is_dead_fish"] is True and rec["is_low_vol_trend"] is True
    c3 = np.full(n, 10.0)
    rec3 = E.compute_single_stock_v3_features(c3 * 0.998, c3 * 1.002, c3 * 0.997, c3, v, ywl_fn=_stub_ywl, fsh=fsh, code6="601128")
    assert rec3["is_dead_fish"] is True and rec3["is_low_vol_trend"] is False
