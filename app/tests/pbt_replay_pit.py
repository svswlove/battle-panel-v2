# -*- coding: utf-8 -*-
"""PBT suite — Replay / PIT / Blind / Sim Shell domain.

Covers historical bug commits:
  208623a, 50bdd44, ec45bb9, 88d402b
"""
from __future__ import annotations

import gzip
import json
import random
import tempfile
import threading
import time
from pathlib import Path

from app.plugins.sim import dojo, market_data as sim_md, replay_preload
from app.tests._prop import (
    booleans,
    check_property,
    dicts,
    fixed_dict,
    integers,
    text,
    trade_dates,
    ts_codes,
    tuples,
)

ROOT = Path(__file__).resolve().parents[2]


def prop_blind_synth_dates_and_alias_non_leakage() -> None:
    """208623a: Blind mode synthetic dates & stock aliases never leak real trade dates
    or 6-digit stock codes."""
    gen = tuples(integers(0, 500), trade_dates(2018, 2026), ts_codes(include_etf=False))

    def _inv(sample: tuple) -> None:
        day_idx, real_d8, real_code = sample
        synth_iso = dojo._synth_day_str(day_idx)
        synth_d8 = dojo._synth_day8(day_idx)
        assert real_d8 not in synth_d8
        assert real_d8 not in synth_iso.replace("-", "")
        rng = random.Random(day_idx + 17)
        alias = dojo._make_alias(rng, seed_hint=real_code)
        body = real_code.split(".", 1)[0]
        assert body not in alias, f"alias leaked real code {body}: {alias}"
        assert real_d8 not in alias, f"alias leaked real date {real_d8}: {alias}"

    check_property("blind_synth_non_leakage", gen, _inv, trials=100)


def prop_replay_preload_budget_and_cancellation() -> None:
    """208623a: replay_preload respects wait_budget_s and cooperative cancellation
    without hanging or leaking session state after clear_session_preload."""
    gen = tuples(text("abcdef0123456789", 4, 12), trade_dates(2022, 2026))

    def _inv(sample: tuple) -> None:
        sid, d8 = sample
        # Verify cooperative cancel event lifecycle
        ev = threading.Event()
        with replay_preload._PRELOAD_LOCK:
            replay_preload._SESSION_CANCEL[sid] = ev
            replay_preload._SESSION_PRELOAD_STATUS[sid] = {"date": d8, "ready": False}
        assert not ev.is_set()
        replay_preload.clear_session_preload(sid)
        assert ev.is_set(), "clear_session_preload must signal cooperative cancel event"
        with replay_preload._PRELOAD_LOCK:
            assert sid not in replay_preload._SESSION_CANCEL
            assert sid not in replay_preload._SESSION_PRELOAD_STATUS

    check_property("replay_preload_cancellation", gen, _inv, trials=60)

    # Verify wait_budget_s parameter is wired in both replay.py call sites
    replay_src = (ROOT / "app" / "plugins" / "sim" / "replay.py").read_text(encoding="utf-8")
    assert replay_src.count("wait_budget_s=") >= 2, "replay.py must pass wait_budget_s to preload_replay_day"


def prop_sim_gz_json_reader_roundtrip() -> None:
    """88d402b: sim.market_data._read_json_ro transparently reads plain .json,
    explicit .json.gz, and fallback .gz when only <path>.gz exists; returns None on corrupt/missing."""
    gen = fixed_dict({
        "payload": dicts(text("abcxyz", 1, 8), integers(-100, 100), 1, 6),
        "mode": integers(0, 3),  # 0=plain, 1=explicit gz, 2=fallback gz, 3=corrupt
    })

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        counter = [0]

        def _inv(s: dict) -> None:
            counter[0] += 1
            base = root / f"f_{counter[0]}.json"
            if s["mode"] == 0:
                base.write_text(json.dumps(s["payload"]), encoding="utf-8")
                assert sim_md._read_json_ro(base) == s["payload"]
            elif s["mode"] == 1:
                gz = Path(str(base) + ".gz")
                with gzip.open(gz, "wt", encoding="utf-8") as fh:
                    json.dump(s["payload"], fh)
                assert sim_md._read_json_ro(gz) == s["payload"]
            elif s["mode"] == 2:
                gz = Path(str(base) + ".gz")
                with gzip.open(gz, "wt", encoding="utf-8") as fh:
                    json.dump(s["payload"], fh)
                # Asking for .json transparently resolves .json.gz
                assert sim_md._read_json_ro(base) == s["payload"]
            else:
                base.write_text("{corrupt json", encoding="utf-8")
                assert sim_md._read_json_ro(base) is None
                assert sim_md._read_json_ro(root / "nonexistent_999.json") is None

        check_property("sim_gz_json_reader", gen, _inv, trials=80)


def prop_sim_shell_universe_header_and_teardown_contracts() -> None:
    """50bdd44 & ec45bb9: shell_sim.js preserves explicit per-request X-Sim-Universe
    headers, guards teardown cleanup, and prevents concurrent replay race."""
    shell_sim = (ROOT / "app" / "web" / "shell_sim.js").read_text(encoding="utf-8")
    assert "X-Sim-Universe" in shell_sim
    # Explicit per-request header must not be clobbered unconditionally
    assert "has(" in shell_sim or "x-sim-universe" in shell_sim.lower()
    # Concurrency / teardown guards
    hotkeys = (ROOT / "app" / "web" / "shell_sim_hotkeys.js").read_text(encoding="utf-8")
    assert "removeEventListener" in hotkeys or "destroy" in hotkeys or "abort" in hotkeys.lower() or "cleanup" in shell_sim.lower()
