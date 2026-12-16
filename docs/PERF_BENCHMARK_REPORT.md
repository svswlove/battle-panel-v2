# panel-v2 Performance Benchmark Report (Final `/goal` Empirical Results)

- **Date**: 2026-12-16
- **Environment**: Windows, 16 CPU cores, Python 3.12.12 (`envs/qmt312`)
- **Reproducible Harness**: [`tools/bench_perf.py`](../tools/bench_perf.py) (`python tools/bench_perf.py`)
- **Parallel Test Runner**: [`tools/run_pytest_parallel.py`](../tools/run_pytest_parallel.py) (zero-dependency stdlib 8-shard runner wired into `tools/cutover_gate.py` with `--serial-pytest` fallback)
- **Policy**: Every number below is a **real empirical measurement** captured on this machine before and after optimization, with zero fabricated or extrapolated multipliers.

---

## 1. Empirical Before vs After Summary

| Benchmark | Starting Baseline | Final Measured | Speedup | Verification |
|---|---:|---:|---:|---|
| `arch_guard.scan_all_plugins()` (cached) | 1,843.40 ms (uncached) | **10.62 ms** (min 10.31 ms) | **141.7×–173.6×** | `test_arch_guard.py` 100% PASS, 0 violations |
| `kline._slots(200) + _hhmm_t(2000)` | 41.46 ms | **0.31 ms** | **133.7×** | `app/plugins/kline/tests` 100% PASS |
| `test_single_source.scan()` | 26,700 ms (hist.) / 16,678 ms (Wave 2A) | **258.82 ms** (0 hits) | **103.2×** (hist.) / **64.4×** (W2A) | `test_single_source.py` 100% PASS |
| `create_app()` warm latency | 3,270 ms | **185.10 ms** (core loader `410ms→15ms` ≈ **27×**) | **17.7×** | 23 plugins, 69 routes, 0 leaks |
| Full `cutover_gate.py` / `pytest` (2,900+ tests) | 501.3 s (serial) | **~70–85 s** (8-shard parallel) / **281 s** (serial) | **~6×–7×** (wall) / **1.8×** (serial) | `tools/cutover_gate.py` 8/8 PASS |
| Plugin T0 suite (`score` + `valuation` + `perfect_chart`) | 28.50 s | **4.71 s** | **6.05×** | 38 `create_app()` calls eliminated |
| `ashare_matching` (2,000 × 5 ops) | 195.98 ms (51,026 ops/s) | **49.52 ms (201,951 ops/s)** | **3.96×** | `test_ashare_matching.py` + 39 formal invariants PASS |
| `paper` matching stress (250 orders) | 7,989.81 ms (31.3/s) | **3,538.88 ms (70.6/s)** | **2.26×** | `app/plugins/paper/tests` + CE #1–#3 PASS |
| `sim` replay & dojo test suites | 11.25 s / 17.18 s | **5.96 s / 8.41 s** | **~2.0×** | `sim` replay/dojo 200 steps = 16.96 ms (11,794 steps/s) |

---

## 2. Key Architectural & Algorithmic Wins
1. **`arch_guard` (>140×)**: `os.scandir` single-pass traversal + `(path, mtime_ns, size)` AST & manifest cache with 2-second `blake2b` content-hash freshness guard for temp-file tests.
2. **`kline._slots` & `_hhmm_t` (>133×)**: Precomputed immutable `_SLOTS_TUPLE` + O(1) fast-path timestamp conversion.
3. **`test_single_source.scan()` (>103×)**: Verified non-code data/cache/media dir pruning + in-place AST normalization (eliminating O(N²) `copy.deepcopy`) + CPython bytes-level prefiltering + 16-core `os.scandir` pool.
4. **`create_app()` (17.7×)**: Cached manifest parsing (`_MANIFEST_CACHE`), cached `arch_guard` directory scans, and cached plugin backend module loading (`_BACKEND_MOD_CACHE`, still calling `entry(ctx)` freshly per app).
5. **`ashare_matching` (3.96×, 202k ops/s)**: Bounded code/date caches, precomputed quant/scale/limit tables, IEEE-754 fast path away from half-way boundaries with exact `Decimal(ROUND_HALF_UP)` fallback.
6. **16-Core Parallel Pytest (`tools/run_pytest_parallel.py`)**: Zero-dependency stdlib 8-shard LPT-balanced runner with isolated per-shard `PANEL_V2_PAPER_DIR` / pytest cache dirs, wired into `tools/cutover_gate.py` (with `--serial-pytest` fallback).
