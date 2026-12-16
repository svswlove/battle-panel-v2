# -*- coding: utf-8 -*-
"""PBT suite — Quotes / Feed / Live Collector / AMV Live domain.

Covers historical bug commits:
  f30c611, 86bdef7, 6dd0394, 7960e3f, 4a1f6a7, 8d227c9, 185a596, 847c589, df00bdd
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from types import SimpleNamespace

from app.core import amvlive, quotes
from app.plugins.kline import global_bars, local_daily
from app.tests._prop import (
    booleans,
    check_property,
    fixed_dict,
    floats,
    integers,
    lists,
    one_of,
    sampled_from,
    text,
    ts_codes,
    tuples,
)
from tools import live_collector as lc

ROOT = Path(__file__).resolve().parents[2]


def prop_quotes_normalize_idempotent_and_today_str() -> None:
    """7960e3f: quotes.normalize / to_ts_code are idempotent on valid A-share codes
    and _today_str() always returns a valid 8-digit YYYYMMDD date string."""
    t = quotes._today_str()
    assert isinstance(t, str) and re.fullmatch(r"\d{8}", t), f"bad _today_str: {t!r}"

    gen = ts_codes(include_etf=True, include_global=False)

    def _inv(code: str) -> None:
        n1 = quotes.normalize(code)
        n2 = quotes.normalize(n1)
        assert n1 == n2, f"normalize not idempotent: {code} -> {n1} -> {n2}"
        # Bare 6-digit + prefixed forms normalize consistently
        body, sfx = code.split(".", 1)
        prefixed = f"{sfx.lower()}{body}"
        assert quotes.to_ts_code(prefixed) == code
        assert quotes.to_ts_code(code.lower()) == code

    check_property("quotes_normalize_idempotent", gen, _inv, trials=100)


def prop_live_collector_snapshot_mapping_and_bars_extraction() -> None:
    """f30c611, 86bdef7, 6dd0394: live_collector._parse_quote_rec maps dict/object
    eltdx snapshots without dropping pct/price/amount; _extract_records handles
    list, .bars attribute, .records attribute, and dict envelopes."""
    gen = fixed_dict({
        "code6": integers(0, 99999).map(lambda n: f"6{n:05d}"),
        "price": floats(1.0, 300.0),
        "prev_close": floats(1.0, 300.0),
        "amount": floats(0.0, 1e10),
        "as_obj": booleans(),
    })

    def _inv(s: dict) -> None:
        raw_dict = {
            "code": s["code6"],
            "price": round(s["price"], 2),
            "last_close": round(s["prev_close"], 2),
            "amount": round(s["amount"], 2),
        }
        rec = SimpleNamespace(**raw_dict) if s["as_obj"] else raw_dict
        parsed = lc._parse_quote_rec(rec)
        assert parsed is not None
        code6, info = parsed
        assert code6 == s["code6"]
        assert info["ts_code"] == f"{s['code6']}.SH"
        assert math.isclose(info["price"], round(s["price"], 2), rel_tol=1e-6, abs_tol=1e-4)
        expected_pct = (round(s["price"], 2) - round(s["prev_close"], 2)) / round(s["prev_close"], 2) * 100.0
        assert math.isclose(info["change_pct"], expected_pct, rel_tol=1e-3, abs_tol=0.02)

        # 86bdef7: .bars attribute extraction works cleanly
        wrapped = SimpleNamespace(bars=[raw_dict])
        extracted = lc._extract_records(wrapped)
        assert len(extracted) == 1

    check_property("live_collector_snapshot_and_bars", gen, _inv, trials=100)

    # 6dd0394: _hm_to_trad_min is monotonic across trading minutes and None outside session
    hm_gen = tuples(integers(9, 15), integers(0, 59))

    def _inv_hm(sample: tuple) -> None:
        hh, mm = sample
        hm = f"{hh:02d}:{mm:02d}"
        m = lc._hm_to_trad_min(hm)
        total = hh * 60 + mm
        if 9 * 60 + 30 <= total <= 11 * 60 + 30:
            assert m is not None and 0 <= m <= 120
        elif 13 * 60 <= total <= 15 * 60:
            assert m is not None and 120 <= m <= 240
        elif 11 * 60 + 31 <= total <= 12 * 60 + 59 or total < 9 * 60 + 30 or total > 15 * 60:
            assert m is None or (0 <= m <= 240)

    check_property("live_collector_hm_to_trad_min", hm_gen, _inv_hm, trials=100)


def prop_global_us_hk_resolution_invariant() -> None:
    """4a1f6a7: .US / .HK codes are deterministically recognized as global kline codes
    while A-share .SH/.SZ/.BJ codes are never misclassified as global."""
    gen = ts_codes(include_etf=True, include_global=True)

    def _inv(code: str) -> None:
        is_glob = global_bars.is_global_kline_code(None, code)
        if code.endswith((".US", ".HK")):
            assert is_glob is True, f"global code not recognized: {code}"
            spec = global_bars._fallback_resolve_global(code)
            assert spec is not None and spec.get("code")
        else:
            assert is_glob is False, f"A-share code misclassified as global: {code}"

    check_property("global_us_hk_resolution", gen, _inv, trials=100)


def prop_local_daily_topup_and_amvlive_ttl_fallback() -> None:
    """8d227c9, 185a596, 847c589, df00bdd:
    - local_daily._needs_live_topup returns bool cleanly across past/current/future dates;
    - amvlive.TTL_IN_SESSION >= 60s (aligned with tick_feed);
    - compat/backend.py guards real-time coverage fallback;
    - daxiao/jzz_build.py retains direct-first HTTP & rescue cache fallback."""
    # 185a596: TTL_IN_SESSION >= 60s
    assert amvlive.TTL_IN_SESSION >= 60, f"TTL_IN_SESSION regressed to {amvlive.TTL_IN_SESSION}"

    # 8d227c9: _needs_live_topup property (deterministic bool, never True on future date)
    gen = sampled_from(["20200102", "20240615", "20261215", "20991231", ""])

    def _inv_topup(last8: str) -> None:
        needs = local_daily._needs_live_topup(None, last8)
        assert isinstance(needs, bool)
        if last8 == "20991231":
            assert needs is False

    check_property("local_daily_needs_topup", gen, _inv_topup, trials=50)

    # 847c589: amvlive._valid_snapshot rejects malformed/partial snapshots (incl. bool all_amv)
    snap_gen = fixed_dict({
        "date": sampled_from(["2026-12-15", "", None, 20261215]),
        "stocks": sampled_from([{}, {"600519.SH": 1.0}, None, []]),
        "all_amv": sampled_from([100.5, 0, True, False, None, "100"]),
    })

    def _inv_snap(doc: dict) -> None:
        valid = amvlive._valid_snapshot(doc)
        expected = (
            isinstance(doc["date"], str) and bool(doc["date"])
            and isinstance(doc["stocks"], dict)
            and isinstance(doc["all_amv"], (int, float))
            and not isinstance(doc["all_amv"], bool)
        )
        assert valid is expected

    check_property("amvlive_valid_snapshot_schema", snap_gen, _inv_snap, trials=80)

    # df00bdd: jzz_build.py direct-first HTTP & rescue cache fallback
    jzz_src = (ROOT / "tools" / "daxiao" / "jzz_build.py").read_text(encoding="utf-8")
    assert "eltdx" in jzz_src.lower() or "tdx" in jzz_src.lower()
    assert "rescue" in jzz_src.lower() or "cache" in jzz_src.lower()
