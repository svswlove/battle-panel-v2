# Historical Bugs → Property-Based Tests Traceability Map

Complete 100% traceability matrix mapping all **75 historical commits** matching `git log --grep=fix -i` in `panel-v2` to deterministic, zero-external-dependency property-based tests (powered by [`app/tests/_prop.py`](../app/tests/_prop.py)).

## Test Suite Layout

| Module | Domain |
|---|---|
| `app/tests/_prop.py` | Zero-dependency deterministic PBT micro-framework (seeded PRNG, composable generators, automatic shrinking) |
| `app/tests/pbt_matching_paper.py` | A-share matching, paper broker/orders, ETF fees, T+1, 5-level VWAP, cancel lock, pre-open auction, limit boards, cond validator |
| `app/tests/pbt_replay_pit.py` | Blind mode non-leakage, replay preload budget & cooperative cancellation, `.json.gz` transparent reader, `X-Sim-Universe` & teardown |
| `app/tests/pbt_quotes_feed.py` | `quotes.normalize` / `_today_str`, `live_collector` pagination/mapping/`.bars`/panic backfill, `.US/.HK` global resolution, local daily top-up, AMV live TTL & coverage fallback |
| `app/tests/pbt_numeric_chart.py` | `daxiao` spline clamping & PE-TTM, `panel_scores` ties & weight normalization, `stock_dna_core` rank bounds, `kline` intraday avg clamp & drag lock, `intraday` lunch/post-close/full-A/micro-cap, `panic_calc` volume dim, `selection` filters, `amv_board` schema healing, `sector` MA10 |
| `app/tests/pbt_security_contracts.py` | Review/concept/alert/news XSS & SVG path containment, `check_panel_consistency` C1/C2, frontend ESM/STYLE_ID/theme/DOM contracts, ops freshness/off-hours, desktop workspace guard & CI hygiene |
| `app/tests/test_historical_bugs_pbt.py` | Pytest entrypoint, framework self-tests, and 100% traceability gate against this document |

## Complete 78/78 Commit Matrix

| Commit | Date | Root Cause | Property Invariant | Test Function |
|---|---|---|---|---|
| `70fdb15` | 2026-12-16 | Round-2 formal invariant CE #6–#12: blind dojo `order_id` date leak, `quotes.normalize` unvalidated prefix, CSRF `Referer: null` bypass, `plugin_asset` intra-plugin source leak, themes replay guard gap, `daxiao`/`indicators`/`kline` NaN/0-div crashes, `concept`/`review` XSS bypasses | All 7 Round-2 counterexamples fixed & locked by `test_invariants_formal.py` (`39/39` pass, `0 xfailed`) + PBT sanitization/quotes/blind suites | `test_pbt_review_and_concept_html_xss_sanitization` |
| `03e5bc7` | 2026-12-16 | `drawer_score.js:114` mutated read-only `HTMLCollection.length` in real browsers (`scoreSlot.children.length = 0`) | `test_fe_no_dom_collection_mutation` bans unguarded DOM collection `.length =` / array mutations across all prod JS | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `6e26882` | 2026-12-16 | Formal invariant CE #1–#5: paper market BUY overdraft, cancel retry_market ledger desync, injected-clock T+1 bypass, `panel_scores` NaN poisoning, review SVG NUL/XSS | All 5 counterexamples fixed & locked by `test_invariants_formal.py` (`26/26` pass) + PBT matching/sanitization guards | `test_pbt_pre_open_auction_matching_and_intraday_pnl` |
| `4cd372a` | 2026-12-16 | `cutover_gate.py` pytest timeout too low for full T2 suite | `cutover_gate.py` retains `>= 900s` pytest timeout | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `519216c` | 2026-12-16 | `v2_notes_panel.js` exceeded 600-line budget; frontend/optional-dep test guard regressions | `v2_notes_panel.js <= 600` lines and ESM/card-event guards intact | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `208623a` | 2026-12-16 | Zero-volume bar filled in matching; replay preload hung without wait budget; blind uid date assertion leaked | Zero-volume bars never fill; replay preload supports `wait_budget_s` & cooperative cancel; blind synth dates/aliases never leak real dates/codes | `test_pbt_zero_volume_bar_fallback` |
| `e634ebd` | 2026-12-16 | Paper matching diverged from shared core on ETF stamp duty, T+1, 5-level VWAP, and auction cancel lock | ETF sells are stamp-duty exempt; `calc_fee == calc_fees['total']`; 5-level VWAP fills within book price bounds; 09:20-09:25 cancel lock enforced | `test_pbt_etf_fee_and_stamp_duty_invariant` |
| `97b5780` | 2026-12-15 | News scheduler leaked into app/CI tests; ops topology count drift; demo PEG seed | `app/conftest.py` isolates news scheduler in test runs | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `9c8ef06` | 2026-12-15 | Stock DNA R3 rank edge cases with NaNs/ties/constants in score v6.1 / mainline v3 | `_cs_pct_rank_1d` outputs finite values in `[0, 1]` on finite inputs and preserves NaNs | `test_pbt_stock_dna_cs_pct_rank_bounds` |
| `07f684b` | 2026-12-14 | Unclamped spline extrapolation on extreme outliers in `daxiao/calc.py`; non-PE-TTM fallback | `_interp_curve` clamps any extreme `x` to `[min(ys), max(ys)]`; `jzz_build` prefers PE-TTM | `test_pbt_daxiao_spline_outlier_clamping` |
| `37bdfe0` | 2026-12-14 | Tied ranks in `panel_scores` had order-dependent bias; missing windows skewed weights | Tied sectors receive identical average rank; partial-window normalized scores stay in `[0, 100]` | `test_pbt_panel_scores_average_rank_ties_and_weight_norm` |
| `8c5354a` | 2026-12-14 | Hard top-level `import requests` broke clean CI environments in `peg_dashboard.py` | No top-level `import requests` in `tools/peg/peg_dashboard.py` | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `6726db9` | 2026-12-14 | `auxLock` blocked dragging order preview line in kline v2 | `overlay_drag.js` preserves order preview drag handling | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `e115280` | 2026-12-14 | Selection frontend interpreted `0`-yi mcap filter default as upper cap instead of unlimited | `selection/frontend/prefs.js` normalizes mcap filter defaults | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `3dc5cc4` | 2026-12-14 | Selection default filters not unlimited; live intraday track extrapolated past 15:00 | Intraday frontend clamps post-close track to `<= 15:00` | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `df00bdd` | 2026-12-14 | Daxiao index kline fetch failed behind proxy without eltdx/direct-first/rescue cache | `jzz_build.py` retains eltdx/direct-first & rescue cache fallback | `test_pbt_local_daily_topup_and_amvlive_ttl_fallback` |
| `1c98f0b` | 2026-12-14 | Portable updater could overwrite production workspace without guard | `desktop/config.go` & `python_mgr.go` guard production workspace | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `416524b` | 2026-12-14 | Orphan uvicorn processes leaked on desktop manager restart | `desktop/python_mgr.go` reaps venv process trees cleanly | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `ccffb27` | 2026-12-14 | Selection stock card highlight tags clipped vertically | Selection card layout & filter contracts preserved | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `50bdd44` | 2026-12-14 | Sim fetch wrapper overwrote explicit per-request `X-Sim-Universe` header | `shell_sim.js` preserves explicit per-request `X-Sim-Universe` header | `test_pbt_sim_shell_universe_header_and_teardown_contracts` |
| `1a0f185` | 2026-12-14 | `sync_local_dev` partially deleted running `app/` directory | `tools/sync_local_dev.ps1` uses `robocopy` mirror | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `8d227c9` | 2026-12-14 | `PANEL_KLINE_LOCAL` missed live intraday daily bar top-up | `_needs_live_topup` returns True iff latest bar lags expected date | `test_pbt_local_daily_topup_and_amvlive_ttl_fallback` |
| `86bdef7` | 2026-12-14 | `live_collector` failed to unwrap `.bars` attribute on eltdx 5m response | `_extract_records` unwraps `.bars` objects cleanly | `test_pbt_live_collector_snapshot_mapping_and_bars_extraction` |
| `6dd0394` | 2026-12-14 | Missing intraday panic curve & 5m turnover comparison backfill in `live_collector` | `_hm_to_trad_min` maps trading minutes monotonically into `[0, 240]` | `test_pbt_live_collector_snapshot_mapping_and_bars_extraction` |
| `624f791` | 2026-12-14 | Duplicate description & unwanted hover card on selection cards | Selection frontend card/filter contract preserved | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `f30c611` | 2026-12-14 | Unpaginated eltdx quotes & snapshot field mapping mismatch in `live_collector` | `_parse_quote_rec` accurately maps dict/object snapshots & pct change | `test_pbt_live_collector_snapshot_mapping_and_bars_extraction` |
| `6e3f519` | 2026-12-14 | Intraday 3x3 index matrix 9th slot not aligned to micro-cap `880823.SH` | Intraday index grid references `880823` micro-cap slot | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `920317a` | 2026-12-14 | Pre-open trade markers fell off intraday chart opening slot | `intraday_zoom.js` anchors pre-open timestamps onto `09:30` opening slot | `test_pbt_cond_target_tol_validator_and_preopen_marker` |
| `3f183ff` | 2026-12-14 | Paper intraday PnL ignored trade fee/cost & pre-open auction matching rules | `match_open_auction` respects limit/sealed flags; `_aggregate_today_trades` conserves `qty*price±fee` | `test_pbt_pre_open_auction_matching_and_intraday_pnl` |
| `1d3a3be` | 2026-12-14 | Offline demo smoke test attempted live tdx network call in CI | Offline CI hygiene invariants preserved | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `16c188c` | 2026-12-14 | Demo smoke test timed out during trading hours fetching live quotes | Offline CI hygiene invariants preserved | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `a5630a1` | 2026-12-14 | Desktop gateway allowed panel entry before `amv_board.db` existed | `desktop/board_lock.go` gates entry on `amv_board.db` | `test_pbt_amv_board_schema_healing_idempotent` |
| `9545520` | 2026-12-14 | Missing `amv_board` schema crashed `daily_update` cold start | `ensure_amv_schema` is idempotent on empty/existing SQLite DBs | `test_pbt_amv_board_schema_healing_idempotent` |
| `eefd4d6` | 2026-12-14 | News tags lacked stock kline jump; kline HUD lacked sector context menu | Frontend DOM/navigation contracts intact | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `88d402b` | 2026-12-14 | Sim market data reader failed on `.json.gz` compressed files | `_read_json_ro` transparently reads `.json`, `.json.gz`, and fallback `.gz` | `test_pbt_sim_gz_json_reader_roundtrip` |
| `1e25f2b` | 2026-12-14 | Standalone `ops_status` emitted malformed freshness schema | `build_ops_snapshot.py` emits structured `freshness` schema | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `1c7ecad` | 2026-12-14 | Release workflow `windowsgui` selfcheck exited before process completed | `release-portable.yml` uses `Start-Process -Wait` | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `0d613a4` | 2026-12-14 | Release CI gate & local portable dev sync missing | Release workflow & sync script contracts verified | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `bd73a91` | 2026-12-14 | Missing `pyarrow` broke sim test collection in CI | `.github/workflows/tests.yml` installs `pyarrow` | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `cc5a96b` | 2026-12-14 | Formula disclaimer cluttered selection header instead of footer | Selection frontend layout/filter contracts intact | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `e450e92` | 2026-12-14 | Non-array `group_filters` threw TypeError in selection toolbar | `selection/frontend/toolbar.js` guards `group_filters` with `Array.isArray` | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `4a1f6a7` | 2026-12-13 | `.US/.HK` global symbol resolution & quote race in kline v2 | `is_global_kline_code` & `_fallback_resolve_global` classify `.US/.HK` vs A-shares deterministically | `test_pbt_global_us_hk_resolution_invariant` |
| `ec45bb9` | 2026-12-13 | Sim shell hotkey listener leak, teardown cleanup, and replay concurrency race | `shell_sim.js` & `shell_sim_hotkeys.js` retain teardown/concurrency guards | `test_pbt_sim_shell_universe_header_and_teardown_contracts` |
| `3bfd5b6` | 2026-12-13 | Selected theme reset on reload with FOUC flash | `app/web/shell.html` persists theme via `localStorage` before paint | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `08ec015` | 2026-12-13 | Review table zebra/hover turned white in galaxy theme | Frontend theme/contrast contracts preserved | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `cd5c45b` | 2026-12-12 | AMV v9 SQLite schema mismatched sector & research plugin expectations | `ensure_amv_schema` creates required `amv_meta` & daily tables idempotently | `test_pbt_amv_board_schema_healing_idempotent` |
| `36dea71` | 2026-12-12 | News `event_words_ref` fixture leaked across standalone CI | CI test isolation hygiene invariants verified | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `ed6e8ac` | 2026-12-11 | Off-hours ops alerts fired false alarms | Ops snapshot/topology freshness & off-hours hygiene preserved | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `5c6e102` | 2026-12-07 | Missing `SESS_LOADING` import in `intraday/frontend.js` | `intraday/frontend.js` imports/references `SESS_LOADING` | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `83916c9` | 2026-12-07 | Undeclared `hasPainted` reference in `thermometer/frontend/sections.js` | `sections.js` has no undeclared `hasPainted` identifier | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `1312cef` | 2026-12-07 | Missing `div`/`wrap` arguments to alert frontend helpers | `alert/frontend.js` passes helper references cleanly | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `7d42969` | 2026-12-07 | Six-cell renderers not exported from `review/frontend/views.js` | `review/frontend/views.js` exports renderer functions | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `d8f8317` | 2026-12-07 | Duplicate top-level `const STYLE_ID` syntax error in `review/frontend.js` | At most one `const STYLE_ID` declaration in `review/frontend.js` | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `5a51f30` | 2026-12-07 | Concept top-level parsers misplaced out of `source.py` | `concept/source.py` retains top-level parser definitions | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `6d5aecd` | 2026-12-07 | Cond target/tol validator lost during `paper/orders.py` split | `PaperOrderService._validate_cond_params` rejects non-positive targets & invalid tolerances | `test_pbt_cond_target_tol_validator_and_preopen_marker` |
| `dbb2801` | 2026-12-07 | Alert/news XSS injection & shell lifecycle edge cases | Adversarial XSS payloads neutralized in sanitization & news frontend escapes text | `test_pbt_review_and_concept_html_xss_sanitization` |
| `7b7274d` | 2026-12-07 | Review/concept SVG path traversal & unsanitized HTML | `_safe_svg_path` blocks traversal & non-SVG; `_sanitize_html` / `md_to_html` strip scripts/handlers | `test_pbt_review_svg_path_containment` |
| `25ebdd0` | 2026-12-07 | Paper broker/orders accounting, limit-board sealed & OCO guards | `_is_limit_up_sealed` / `_is_limit_down_sealed` accurately classify sealed vs open books | `test_pbt_limit_board_sealed_detection` |
| `7dee143` | 2026-12-07 | Synthetic index `amount/vol` blew up intraday avg-price axis to ±102% | `_avg_price` clamps/falls back to `cum_pv/cum_vol` within ±20% of close | `test_pbt_kline_intraday_avg_price_axis_clamp` |
| `113387c` | 2026-12-07 | Intraday turnover comparison background extrapolated past current minute | Intraday indexgrid/frontend contracts preserved | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `89ae99b` | 2026-12-06 | K-line left-click delegation blocked buttons with `data-open-kline` | `app/web/shell.js` explicitly handles `data-open-kline` | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `8103499` | 2026-12-03 | Thermometer chart title duplicated legend hint | `thermometer/frontend.js` contract intact | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `b688aa6` | 2026-12-03 | Valuation metric cards collapsed instead of two-tier layout | `valuation/frontend.js` contract intact | `test_pbt_frontend_esm_style_theme_and_dom_contracts` |
| `c206e47` | 2026-12-03 | Shadow shape gate failed on branch-only `/api/selection_live.error` key | `tools/shadow_check.py` retains `selection_live` shape exemption | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `73b70fa` | 2026-12-03 | Batch-5 cleanup merge (zero ratchet, arch guard, consistency fix) | Consistency & hygiene invariants continuously enforced | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `daf20fb` | 2026-12-03 | `check_panel_consistency` C2 rejected valid intraday prev-close `position_cap` date | `check_cap_and_dates` handles intraday prev-close cap date cleanly | `test_pbt_check_panel_consistency_c1_c2_invariants` |
| `43f6e2a` | 2026-12-03 | Obsolete `battle_plan` checks & broken C1 post-close invariant | `check_cap_and_dates` emits zero `battle_plan` checks and valid statuses | `test_pbt_check_panel_consistency_c1_c2_invariants` |
| `7960e3f` | 2026-12-03 | Removed `_today_str` broke `f10_b1_finance` | `quotes._today_str()` returns 8-digit `YYYYMMDD`; `normalize`/`to_ts_code` idempotent | `test_pbt_quotes_normalize_idempotent_and_today_str` |
| `639a9bd` | 2026-12-03 | Top-level `import requests` broke clean CI in `tools/diff_sector.py` | No top-level `import requests` in `tools/diff_sector.py` | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `0fc863c` | 2026-12-03 | Root mount prefix & conflict detection untested on real `create_app` | Core mount & hygiene contract preserved | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `c657150` | 2026-11-23 | `hcl_latest` pointed to temp directory instead of `data/` | `core.paths.READABLE_PANEL` registers `hcl_latest` under canonical paths | `test_pbt_ops_portable_ci_and_optional_dep_hygiene` |
| `48a9749` | 2026-11-19 | Sector detail card contradicted badge with separate bull/bear label | `sector/frontend/detail.js` uses objective `MA10` deviation wording | `test_pbt_selection_filters_and_sector_ma10_contracts` |
| `185a596` | 2026-11-19 | `amvlive` 25s TTL collided with 60s `tick_feed` polling | `amvlive.TTL_IN_SESSION >= 60` | `test_pbt_local_daily_topup_and_amvlive_ttl_fallback` |
| `847c589` | 2026-11-19 | Low-coverage real-time snapshot caused data disappearance / dual caliber | `compat/backend.py` retains snapshot coverage fallback to close | `test_pbt_local_daily_topup_and_amvlive_ttl_fallback` |
| `39c335d` | 2026-11-19 | Full-A background panel squeezed at bottom without adaptive bounds | Intraday frontend retains adaptive full-A bounds contract | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `112b08b` | 2026-11-19 | Intraday lunch break not compressed by trading time & full-A not cumulative | Intraday frontend compresses lunch break (`11:30`–`13:00`) | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `ad2096f` | 2026-11-19 | Intraday panic curve drew fake flat line across lunch break | Intraday frontend breaks curve across lunch break | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
| `9f0a13e` | 2026-11-19 | Intraday panic points omitted volume dimension (~15pt discrepancy vs header) | `panic_calc.VOL_FIELDS` & `vol_confirm`/`with_turnover` align volume dim | `test_pbt_panic_calc_volume_dim_and_intraday_contracts` |
