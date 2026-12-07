# panel-v2 AI-Agent Navigation Map (`PROJECT_MAP`)

> Start here when locating any feature, fixing a bug, or adding/removing a module.
> Only read the specific target module and its test directory; never load the full repository.

## 1. Repository Layout & Ownership Boundaries

| Layer | Path | Purpose | Who May Edit |
|---|---|---|---|
| **Core platform** | `app/core/` | FastAPI host (`main.py`), plugin loader/sandbox (`contract.py`, `manifest.py`, `context.py`, `paths.py`), market quotes/feed (`quotes.py`, `quotes_f10.py`, `quotes_order.py`, `feed.py`, `feed_helpers.py`), notifications/trade clock/prewarm (`notify.py`, `amvlive.py`, `trade_clock.py`, `prewarm.py`, `_file_io.py`), AST scanner (`arch_guard.py`) | Core owner only; manifest contract changes require `docs/CONTRACT.md` + `CORE_VERSION` bump |
| **Shared backend kit** | `app/shared/` | Cross-plugin pure helpers: `plugin_kit.py` (sibling module loader, SQLite/JSON/number helpers), `panel_io.py` (panel/stock/index helpers), `holdings.py` (position parsing/AMV merge), `values.py`, `codes.py` | Core / shared refactor; plugins import from `app.shared.*` freely |
| **Shared frontend & Shell** | `app/web/` | Shell HTML/CSS (`shell.html`, `shell.css`, `themes.css`), modular shell JS (`shell.js` + `shell_caliber.js`, `shell_ctxmenu.js`, `shell_feedback.js`, `shell_search.js`, `shell_status.js`, `shell_theme.js`), annotation tools (`v2_note.js`, `v2_notes_panel.js`), and shared UI layer mounted at `/web/shared/*` (`shared/{format,dom,http,svg}.js`, `components.css`) | Shell/core maintainer; plugin frontends may import `/web/shared/*.js` (or relative `../../../web/shared/*.js` for Node-tested modules) |
| **Domain plugins (20)** | `app/plugins/<id>/` | Self-contained feature plugin (`plugin.json` manifest, `backend.py` + split submodules, optional `root_routes.py`, `frontend.js` + `frontend/*.js`, `tests/`) | Plugin owner; cannot write production `data/panel/` directly or import `app.core.*` (except `contract`/`paths`) or sibling plugins |
| **Contracts & baseline** | `docs/` | `CONTRACT.md` (manifest & sandbox contract), `baseline/` (`routes_openapi_20261202.json`, `shapes_20261202.json`, `pytest_20261202.txt`), `PROJECT_MAP.md`, `PLUGIN_INDEX.md`, `DISASSEMBLY_GUIDE.md` | Task docs may be added; never overwrite frozen `docs/baseline/*` |
| **Gates & offline tools** | `tools/` | `cutover_gate.py` (live HTTP parity & safety gate against `:8810`), `arch_guard_baseline.json` (must stay `[]`), `shadow_check.py`, `ops_runner.py`, `check_panel_consistency.py`, `data_sources/` | Gate & CLI tooling |

## 2. Quick Lookup: "Where Do I Go For X?"

| Task / Symptom | Read First | Run Tests |
|---|---|---|
| Plugin manifest schema, sandbox IO/DB/quote rules | `app/core/contract.py`, `app/core/manifest.py`, `app/core/arch_guard.py` | `python -m pytest app/tests/test_arch_guard.py app/tests/test_contract.py app/tests/test_contract_v2.py -q` |
| HTTP mounting, `/static` or `/web/shared` static serving, health | `app/core/main.py` | `python -m pytest app/tests/test_mount_contract.py app/tests/test_shared_frontend.py -q` |
| Production JSON allowlists / panel DB paths | `app/core/paths.py` | `python -m pytest app/tests/test_panel_artifacts_contract.py app/tests/test_single_source.py -q` |
| QMT/eltdx live quote feed & `order_quote` overlay | `app/core/feed.py`, `app/core/feed_helpers.py`, `app/core/quotes_order.py` | `python -m pytest app/tests/test_feed.py app/tests/test_quote_order.py -q` |
| Top nav tabs (`NAV`), K-line popup/compare stack, right-click menu | `app/web/shell.js`, `app/web/shell_ctxmenu.js`, `app/web/shell_search.js` | `node --test app/tests/js/*.test.mjs` + `python -m pytest app/tests/test_shell_nav_manifest.py app/tests/test_v2_overlay_stack.py -q` |
| Theme tokens, loading shields, cross-card events | `app/web/themes.css`, `app/web/shared/{dom,format}.js` | `python -m pytest app/tests/test_fe_shell_bridge.py app/tests/test_fe_motion_shield.py app/tests/test_fe_card_events.py -q` |
| Domain card logic or API route | See `docs/PLUGIN_INDEX.md` -> jump straight to `app/plugins/<id>/` | `python -m pytest app/plugins/<id>/tests -q` |
| Disabling, removing, or adding a plugin | `docs/DISASSEMBLY_GUIDE.md` | Full suite + `python tools\cutover_gate.py` |

## 3. Hard Architecture Invariants (Enforced by Automated Tests)

1. **`arch_guard_baseline.json` MUST remain `[]`**: No plugin may import `app.core.*` (only `contract` / `paths`), mutate `sys.path`, touch production `data/panel/` outside `ctx.panel_write`/`ctx.state_write`/`ctx.misc_write`, open direct DB connections (`sqlite3.connect`, `duckdb`, etc.), or call network/quote libraries directly (`eltdx`, `xtquant`, `requests`, `httpx`).
2. **Frozen baseline routes (`docs/baseline/`)**: Existing `/api/*` and `/api/p/<id>/*` paths and response shapes are verified live by `tools/cutover_gate.py`. Notice `shell.js` links `dashboard`, `kline`, `amv`, `sector`, `watchlist`, and `selection` overlays across plugins.
3. **Frontend rules**: Zero raw `#hex` literals in card CSS/JS (must use CSS variables from `app/web/themes.css`; exceptions explicitly allowlisted in `app/tests/test_fe_shell_bridge.py`). Files imported directly by Node unit tests (`daxiao/frontend.js`, `intraday/frontend.js`, `thermometer/frontend.js`) must use relative ESM paths rather than leading `/web/shared/...`.
4. **Locked legacy/vendor directories**: Do NOT modify or add/delete files inside `app/plugins/kline/frontend/legacy/*` or `app/plugins/review/frontend/vendor/*`.
