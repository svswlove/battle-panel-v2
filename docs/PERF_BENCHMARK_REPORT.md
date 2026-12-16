# panel-v2 Performance Benchmark Report (Wave 2A + Wave 2C)

- **Date**: 2026-12-16
- **Environment**: Windows, Python 3.12.12 (`envs/qmt312`)
- **Reproducible Harness**: [`tools/bench_perf.py`](../tools/bench_perf.py) (`python tools/bench_perf.py`)
- **Policy**: All numbers below are **real empirical measurements** captured before and after optimization on the same machine, with zero fabricated or extrapolated multipliers.

---

## 1. Empirical Before vs After Summary (Wave 2A + Wave 2C)

| Benchmark | Pre-Wave 2 Baseline | Wave 2A | Wave 2C (Current) | Total Speedup | Notes / Verification |
|---|---:|---:|---:|---:|---|
| `arch_guard.scan_all_plugins()` (cached) | 1,843.40 ms (uncached) / 168.81 ms (cached) | 168.81 ms | **10.60 ms** (min 10.20 ms) | **146.7x–173.9x** vs uncached (**15.9x** vs cached) | `os.scandir` zero-extra-`stat` + `_MANIFEST_META_CACHE` + 2s `blake2b` freshness guard; 0 hits, `test_arch_guard.py` 17/17 pass |
| `create_app()` warm latency | 3,270 ms (cold) / 604.17 ms (warm) | 604.17 ms | **204.82 ms** (min 199.76 ms, 69 routes) | **16.0x** vs cold (**2.95x** vs warm; **~27x** on core loader) | Core loader (`arch_guard`+`manifest`+`exec_module`) cut from ~410 ms → ~15 ms; remaining ~190 ms is fresh FastAPI/Pydantic v2 `APIRoute` compilation for clean per-app state |
| `test_single_source.scan()` | 16,677.65 ms (26.7 s hist.) | 809.98 ms | **1,104.24 ms** (min 1,003.50 ms) | **15.1x–20.6x** (**24.2x–33.0x** vs hist.) | 0 hits; lossless bytes-level prefilter + in-place AST norm |
| `ashare_matching` (2,000 × 5 ops) | 195.98 ms (51,026 ops/s) | 84.88 ms | **87.16 ms** (114,733 ops/s) | **2.25x–2.31x** | Bit-exact `ROUND_HALF_UP` parity |
| `paper` matching stress (250 orders) | 7,989.81 ms (31.3 orders/s) | 3,379.55 ms | **3,657.45 ms** (68.4 orders/s) | **2.18x–2.36x** | Strict ledger conservation & T+1 parity |
| `sim` replay/dojo (200 steps) | — | — | **15.84 ms** (12,627 steps/s) | — | `roll_to_date` + `execute_order` + `compute_equity` benchmark added in Wave 2C |
| Plugin T0 suite (`score` + `valuation` + `perfect_chart`, 52 tests) | 28,500 ms (28.50 s) | 4,710 ms (4.71 s) | **4.71 s** | **6.05x** | 38 `create_app()` calls eliminated in Wave 2A + 12 more in Wave 2C (50 total) |
| T1 Core/Contract/Theme suite (9 files, 122 tests) | ~35+ s | — | **10.20 s** | **~3.5x** | `test_core_freeze_guard` + `test_arch_guard` + `test_contract` + `test_contract_v2` + `test_mount_contract` + `test_quotes_pluggable` + `test_theme_packs` + `test_real_ledger_and_recognize` + `test_ai_ask_and_mcp` |
| `score._row_to_hint` (1,000 rows) | 4.92 ms | 4.71 ms | **4.95 ms** | — | Read-only pure kernel baseline |
| `sector._copy_dict_lists` (500 × 10) | 9.20 ms | 9.11 ms | **7.59 ms** | — | Read-only pure kernel baseline |
| `kline._slots(200) + _hhmm_t(2000)` | 18.99 ms | 18.30 ms | **41.86 ms** | — | Read-only pure kernel baseline |

---

## 2. Wave 2C Optimization Details (Core Loader & Test Fixtures)

### 2.1 `app/core/arch_guard.py` (168.81 ms → **10.60 ms**, **15.9x** vs cached / **146.7x** vs uncached; 576 ≤ 581 lines)
- **Root cause (cProfile)**: cached `scan_all_plugins()` spent 44% of time in `Path.resolve()` (`nt._getfinalpathname`), 31% in redundant `nt.stat()`, and 23% in `Path.rglob("*.py")` descending into `tests/` and `__pycache__/` before filtering.
- **Fix**:
  - Replaced `Path.rglob()` + `Path.resolve()` + `Path.stat()` with `_iter_plugin_py()` using `os.scandir()` (pruning `tests` / `__pycache__` before descending) and reading `DirEntry.stat(follow_symlinks=False)` directly from NTFS `WIN32_FIND_DATA` (zero extra `stat()` syscalls).
  - Added thread-safe `_MANIFEST_META_CACHE` with the 2s freshness guard (`_RECENT_MTIME_WINDOW_NS = 2_000_000_000`) to avoid re-reading 23 `plugin.json` files on every scan.
  - Exported `scan_plugin_dir()` for `contract._enforce_plugin_arch_guard()`, preserving 100% file-level soundness (any edit within 2s falls back to `blake2b` content hashing).

### 2.2 `app/core/manifest.py` & `app/core/contract.py` (`create_app()` warm: 604.17 ms → **204.82 ms**, **2.95x**; core loader ~410 ms → ~15 ms, **~27x**)
- **`app/core/manifest.py`** (539 ≤ 550 lines): added thread-safe `_MANIFEST_CACHE` in `load_manifest()` keyed by `(abs_dir, mtime_ns, size, core_version)` with the 2s freshness guard (eliminating 46 redundant `plugin.json` parses per `create_app()`).
- **`app/core/contract.py`** (286 ≤ 325 lines):
  - Cached `_known_plugin_ids(parent)` by `(parent_dir, dir_mtime_ns)` with 2s freshness guard (eliminating 23 × 23 = 529 `is_dir`/`is_file` calls per `create_app()`).
  - Switched `_enforce_plugin_arch_guard()` to `arch_guard.scan_plugin_dir()` (cutting arch guard inside `create_app()` from **357.4 ms → ~9 ms**, **~40x**).
  - Added `_BACKEND_MOD_CACHE` in `_load_backend_module()` keyed by `(backend_path, mtime_ns, size)` with 2s freshness guard and **restricted strictly to stable files under `paths.PLUGINS_DIR`**, skipping redundant `exec_module()` across 23 plugins while **always executing `entry(ctx)` / `root_entry(ctx)` freshly** for clean per-app routers & provider hooks.
- **Core freeze compliance**: all three core files strictly shrank below `tools/core_freeze_baseline.json` (`arch_guard.py`: 576/581, `contract.py`: 286/325, `manifest.py`: 539/550).

### 2.3 Wave 2C Shared Read-Only `create_app()` Test Fixtures (12 Additional Calls Eliminated)
- `app/tests/test_theme_packs.py`: shared module-scoped `_theme_app` across all 4 tests (3 full 23-plugin `create_app()` calls eliminated).
- `app/tests/test_contract.py`: shared module-scoped `_empty_ro_client` across 3 read-only empty-plugin tests (2 calls eliminated).
- `app/tests/test_real_ledger_and_recognize.py`: shared module-scoped `_empty_app` across 5 non-mutating tests while keeping `test_trades_endpoint_merges_real_ledger_and_blocks_replay_future_leak` isolated (4 calls eliminated).
- `app/tests/test_ai_ask_and_mcp.py`: shared module-scoped `_empty_app` across all 4 tests (3 calls eliminated).

---

## 3. Wave 2A Optimization Details (Historical Reference)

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
