# panel-v2 Performance Benchmark Report (Wave 2A)

- **Date**: 2026-12-16
- **Environment**: Windows, Python 3.12.12 (`envs/qmt312`)
- **Reproducible Harness**: [`tools/bench_perf.py`](../tools/bench_perf.py) (`python tools/bench_perf.py`)
- **Policy**: All numbers below are **real empirical measurements** captured before and after optimization on the same machine, with zero fabricated or extrapolated multipliers.

---

## 1. Empirical Before vs After Summary

| Benchmark | Before (median) | After (median) | Speedup | Notes / Verification |
|---|---:|---:|---:|---|
| `test_single_source.scan()` | 16,677.65 ms | 809.98 ms | **20.59x** | 0 hits (33.0x vs 26.7s historical baseline); `test_scanner_catches_a_real_copy` passes |
| `ashare_matching` (2,000 × 5 ops) | 195.98 ms (51,026 ops/s) | 84.88 ms (117,820 ops/s) | **2.31x** | 44/44 unit tests pass in 0.21s; bit-exact `ROUND_HALF_UP` parity |
| `paper` matching stress (250 orders) | 7,989.81 ms (31.3 orders/s) | 3,379.55 ms (74.0 orders/s) | **2.36x** | 208+ paper tests pass; strict ledger conservation & T+1 parity |
| Plugin T0 suite (`score` + `valuation` + `perfect_chart`, 52 tests) | 28,500 ms (28.50 s) | 4,710 ms (4.71 s) | **6.05x** | 29 `create_app()` calls eliminated across these 3 suites alone |
| `arch_guard.scan_all_plugins` (uncached → cached) | 1,708.72 ms → 151.10 ms | 1,843.40 ms → 168.81 ms | **10.9x–11.3x** | Read-only baseline (already cached in `app/core/arch_guard.py`) |
| `create_app()` warm latency | 531.06 ms (67 routes) | 604.17 ms (69 routes) | — | Read-only baseline (route count grew by 2 from parallel Wave 2A work) |
| `score._row_to_hint` (1,000 rows) | 4.92 ms | 4.71 ms | — | Read-only pure kernel baseline |
| `sector._copy_macro_themes` (500 × 10) | 9.20 ms | 9.11 ms | — | Read-only pure kernel baseline |
| `kline._slots(200) + _hhmm_t(2000)` | 18.99 ms | 18.30 ms | — | Read-only pure kernel baseline |

---

## 2. Optimization Details

### 2.1 `app/tests/test_single_source.py` (16.68s → 0.81s, **20.59x**)
1. **Verified `OH-WorkSpace/data/`**: confirmed 0 duplicate concept/review parser files in `data/` before adding non-code runtime dirs (`data`, `logs`, `cache`, `panel_history`, `outputs`, `results`) plus toolchain/worktree/venv directories (`.hana`, `worktrees`, `venv`, `site-packages`, `_libs`, `msys64`, `fingerprint-chromium`, `_work_apk`, `_tmp*`, `_backup*`, `*-venv`) to `SKIP_DIR_NAMES` / `_should_skip_dir()`.
2. **Eliminated O(N²) `copy.deepcopy(node)` in `_norm_func()`**: each candidate AST is freshly parsed and discarded inside `_scan_raw()`, so stripping docstrings and annotations in-place is 100% semantically identical and removed ~4.6s of pure AST deepcopy overhead.
3. **Mathematically lossless bytes-level pruning**: because `_norm_func()` preserves `node.name` in the SHA-1 digest and `MIN_HITS = 2`, a file cannot produce an AST hit unless at least 2 canonical function names appear as UTF-8 bytes in the raw file. Combined with bytes-level marker & prefilter checks via CPython `fastsearch`, 99%+ of files skip UTF-8 decoding and `ast.parse()`.
4. **2-level `os.scandir` + `ThreadPoolExecutor` single-pass walk & scan**: eliminated redundant `Path` allocations and extra `stat()` syscalls on Windows NTFS.

### 2.2 `app/shared/ashare_matching.py` (195.98 ms → 84.88 ms, **2.31x**, 117,820 ops/s)
- Maintained 100% purity (`allowed_roots = {"__future__", "datetime", "decimal", "math", "typing"}`, zero extra imports).
- Added bounded `_CODE_CACHE` (code split, ETF flag, decimals, tick size, base limit ratio) and `_DATE8_CACHE` (replacing slow `datetime.strptime`).
- Precomputed `_QUANT_TABLE`, `_SCALE_TABLE`, `_LIMIT_MULTS`, session second constants (`_T_0915.._T_1500`), and flat orderbook key tuples (`_ASK_FLAT_KEYS`, `_BID_FLAT_KEYS`).
- Added IEEE-754 fast path for `round_price()` and `calc_limit_prices()` when strictly away (`> 1e-6`/`1e-7`) from `.xx5`/`.xxx5` half-way boundaries, falling back to exact `Decimal(..., ROUND_HALF_UP)` near half-way points (verified 0 mismatches across 100,000 test prices).
- Avoided redundant `dict(book)` / `list(book["asks"])` copies and redundant sorts on already-ordered orderbooks; hoisted decimal precision and rounded limit prices out of the level-consumption loop.

### 2.3 `app/plugins/paper/` Matching Engine (7,989.81 ms → 3,379.55 ms, **2.36x**)
- **Eliminated double `paper_trades.json` atomic fsync per filled order**: in `PaperBroker.order()` (`broker.py` + `broker_acct.py`), check protected overwrite first, update in-memory `trades` and pass `trades` into `_bookkeeping_locked(..., persist_trade=False, trades=trades)` so `_win_stats()` sees the new trade immediately, then persist `paper_trades.json` **once** instead of twice.
- **Single-read `order()` and `cancel()`**: load `trades` once inside `_ledger_lock` and pass it to `_next_order_id`, `_find_duplicate_active`, `_find_duplicate_filled_today`, and `_upsert_trade_locked` (reducing `load_trades()` per order from 4 → 1).
- **Eliminated no-op disk writes in `orders.py`**:
  - `_sync_freeze()`: skip lock + `atomic_write_json` when an immediately-filled order was never in `frozen`, or when the frozen entry is unchanged.
  - `mark_manual_lock()`: skip lock + `atomic_write_json` when `code` is already locked for `today`.
  - `place()` & `_account_view()`: read `account.json` and `manual_orders_state.json` once per phase instead of 6–7 redundant reads per order.
- **Compact JSON serialization in `state.py`**: switched `json.dumps(..., indent=2)` to `separators=(",", ":")`, cutting JSON encode/decode time and disk payload size by ~3x.

### 2.4 Plugin Test Isolation: **38 `create_app()` Calls Eliminated**
Replaced full-app `create_app()` (~530–600 ms each) with lightweight plugin-only `FastAPI()` + `register(PluginContext(load_manifest(PLUGIN_DIR)))` mounts across **11 plugin test files** (36 calls) plus shared a read-only module fixture in `app/tests/test_web_single_source.py` (2 calls):

| File | `create_app()` Eliminated |
|---|---:|
| `app/plugins/score/tests/test_score_plugin.py` | 21 |
| `app/plugins/valuation/tests/test_valuation_plugin.py` | 5 |
| `app/plugins/perfect_chart/tests/test_perfect_chart_plugin.py` | 3 |
| `app/plugins/emotion/tests/test_emotion_contract.py` | 1 |
| `app/plugins/news/tests/test_news_ingest.py` | 1 |
| `app/plugins/paper/tests/test_paper_api.py` | 1 |
| `app/plugins/sector/tests/test_sector_compat_routes.py` | 1 |
| `app/plugins/sector/tests/test_sector_contract.py` | 1 |
| `app/plugins/thermometer/tests/test_breadth_temperature.py` | 1 |
| `app/plugins/thermometer/tests/test_thermometer_contract.py` | 1 |
| `app/plugins/thermometer/tests/test_thermometer_dims.py` | 1 |
| `app/tests/test_web_single_source.py` (shared module fixture) | 2 |
| **Total** | **38** |

*(Untouched per Wave 2A ownership boundaries: `app/plugins/ops/tests/test_ops_topology.py` [2 calls] and `app/plugins/sim/tests/test_destructive_v3.py` [1 call].)*

---

## 3. Verification Output

```text
pytest app/tests/test_single_source.py app/tests/test_ashare_matching.py \
       app/plugins/score/tests app/plugins/valuation/tests app/plugins/paper/tests \
       app/plugins/thermometer/tests app/plugins/sector/tests app/plugins/emotion/tests \
       app/plugins/news/tests app/plugins/perfect_chart/tests -q
-> 654 passed, 4 skipped in 47.52s
```
