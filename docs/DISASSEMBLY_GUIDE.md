# panel-v2 Plugin Disassembly & Assembly Guide (`DISASSEMBLY_GUIDE`)

Use this checklist when **disabling**, **removing**, or **adding** a plugin in `app/plugins/<id>/` without breaking frozen baseline routes or shell bridges.

---

## 1. Temporarily Disable a Plugin (Zero File Deletions)

1. Edit `app/plugins/<id>/plugin.json`: set `"enabled": false`.
2. Check whether any active Shell NAV entry (`app/web/shell_nav.js::NAV`) or overlay (`app/web/shell_overlays.js` / `shell.js`) depends on it:
   - Note `app/tests/test_shell_nav_manifest.py` asserts consistency between `NAV` keys and enabled plugin cards; if disabling a `NAV`-listed plugin intentionally, update `NAV` in `app/web/shell_nav.js` or disable via `NAV` test expectations accordingly.
3. Verify offline & live:
   - `python -m pytest app/tests -q`
   - Restart `:8810` (`POST /api/shell/restart`) and run `python tools\cutover_gate.py` (NOTE: disabling a plugin that owns baseline routes in `docs/baseline/routes_openapi_20261202.json` will intentionally fail frozen baseline parity unless registered in `tools/shadow_check.py::DECLARED_RETIRED_ROUTES` and `docs/baseline/README.md`).

---

## 2. Permanently Remove a Plugin Directory

Before deleting `app/plugins/<id>/`, run this 5-point dependency check:

1. **Baseline routes**: Check `mount` and `root_routes.py` in `docs/PLUGIN_INDEX.md`, and compare against `docs/baseline/routes_openapi_20261202.json`, `tools/shadow_check.py`, and `tools/cutover_gate.py` so no required `/api/...` route disappears unexpectedly.
2. **Shell NAV & bridges**:
   - Search `app/web/shell.js` and `app/web/shell_*.js` for `<id>::`, `/api/p/<id>`, or overlay hooks (`kline`, `amv`, `sector`, `watchlist`, `alert`).
   - Update `app/web/shell_nav.js::NAV` if the plugin had a tab entry (`test_shell_nav_manifest.py`).
3. **Cross-plugin HTTP consumers**:
   - Search `app/plugins/*/frontend.js` and `app/plugins/*/frontend/*.js` for `/api/p/<id>` (for example, `thermometer` fetches `/api/p/emotion/payload`, `sector` fetches `/api/p/score/map`, `intraday` fetches `/api/p/kline/intraday`, multiple cards fetch `ops` `/api/panic`).
4. **Core hooks & prewarm**:
   - Check `app/core/prewarm.py` and registered `ctx.register_hook(...)` providers (notably `ops` provides `ops.run` / `ops.action` / `ops.run_script`, and `paper` provides `paper` service hooks).
5. **Cleanup & verification**:
   - Remove `app/plugins/<id>/`.
   - Remove per-plugin path entries from any global repo checks only if needed (`app/tests/test_fe_*.py`, `app/tests/test_web_single_source.py`).
   - Run `python -m pytest app tools -q` + `node --test app/tests/js/*.test.mjs`.

---

## 3. Add a New Plugin Safely

1. **Scaffold** `app/plugins/<id>/`:
   - `plugin.json` matching `app/core/manifest.py` & `docs/CONTRACT.md` (declare every `data.read`, `data.panel`, `data.json`, `data.lib`, `data.write`, `data.state`, `data.quotes`, etc.).
   - `backend.py`: keep thin HTTP router (`register(ctx)` returning `APIRouter`); reuse `app.shared.plugin_kit`, `app.shared.panel_io`, `app.shared.holdings`, `app.shared.values`, `app.shared.codes`. Only touch `ctx.db_read`, `ctx.panel_json`, `ctx.json_read`, `ctx.lib`, `ctx.quotes`, etc.
   - `frontend.js` (+ optional `frontend/*.js`): pure ES module importing only `/web/shared/*.js` or `./frontend/*.js` (use relative `../../../web/shared/...` if imported by Node unit tests). **Must be born theme-compliant** per `themes/SPEC.md` (zero exemption in `app/core/theme_guard.py`: zero raw `#hex`/`rgba()`, no custom `::-webkit-scrollbar`, use `var(--fx-fast)`/`var(--ease-*)`, no hardcoded theme names, valid tokens only, Canvas/SVG charts subscribe via `subscribeTheme()`/`panel:theme-change` with cleanup, `z-index <= 200`, and user actions emit `:active`/`:focus-visible` + `panel:toast` feedback).
   - `tests/`: add API & contract unit tests following sibling plugin patterns.
2. **If exposing a NAV tab**: add `{ key: '<id>::<card_id>', label: '...', icon: '...' }` to `NAV` in `app/web/shell_nav.js` (or `nav` in `plugin.json`).
3. **Update AI-Agent Docs**: add one row to `docs/PLUGIN_INDEX.md`.
4. **Verify**:
   - `python themes/tools/validate_theme.py --all --strict`
   - `python -m pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py app/tests/test_theme_guard.py app/tests/test_theme_packs.py app/tests/test_contract.py app/tests/test_contract_v2.py app/tests/test_shell_nav_manifest.py app/tests/test_fe_shell_bridge.py app/plugins/<id>/tests -q`
   - Ensure `tools/arch_guard_baseline.json` stays `[]` and `tools/theme_guard_baseline.json` has zero entries for the new plugin.

---

## 4. Swap or Disable a `kind="provider"` Quote / Feed Plugin

`kind="provider"` plugins (e.g. `quotes_tdx`, `feed_qmt`, or future `quotes_akshare` / `quotes_tushare` / `quotes_mock`) supply market-data capabilities (`provides` allowlist: `quotes`, `quotes_ex`, `quotes_f10`, `live_quotes`, `feed`, `amv_live`) through Core hooks (`quotes.provider`, `live_quotes.provider`, `feed.provider`, `amv_live.provider`). Replacing or disabling a provider requires **zero edits** to `app/core/` or any `domain` / `extension` plugin.

### 4.1 Disable a Provider Safely (NullProvider Degradation)

1. Edit `app/plugins/<provider_id>/plugin.json`: set `"enabled": false`.
2. Restart `:8810` (or run tests). Core automatically falls back to its built-in **NullProvider** for the unprovided capabilities (`None` / `[]` / `{}` / empty snapshot); the host and all domain plugins remain healthy with zero crashes.
3. Note: replay-mode Fail-Closed veils in Core (`sim_clock`) remain active regardless of whether a provider is enabled or disabled.

### 4.2 Swap One Provider for Another (e.g. `quotes_tdx` -> `quotes_mock` / `quotes_akshare`)

1. **Disable the old provider first**: set `"enabled": false` in the old provider's `plugin.json`.
   - **Capability conflict rule**: `resolve_plugin_order()` rejects duplicate enabled capabilities across providers (`"能力冲突: ..."`, later plugin `id` alphabetically fails to load). Never leave two enabled providers claiming the same entry in `provides`.
2. **Author / enable the new provider** in `app/plugins/<new_provider_id>/`:
   - In `plugin.json`, set `"kind": "provider"`, `"enabled": true`, and `"provides": [...]` (only allowlisted capability names).
   - In `backend.py::register(ctx)`, load any external/workspace driver SDK exclusively via `ctx.import_provider_sdk(module_name)` (never mutate `sys.path` — R2 stays zero-exemption) and register the matching hook via `ctx.register_hook("<cap>.provider", ...)`.
   - Provider plugins are guaranteed by `resolve_plugin_order()` to load strictly **before** all `domain` and `extension` plugins.
   - Keep R1–R5 and zero-production-write rules 100% intact (`arch_guard` only scopes R6 exemption to declared `provides`, and `cutover_gate` only exempts `urllib.request.urlopen` when `"quotes_f10"` is declared).
3. **Verify (T1 + T2)**:
   - `python -m pytest app/tests/test_core_freeze_guard.py app/tests/test_arch_guard.py app/tests/test_contract.py app/tests/test_contract_v2.py app/plugins/<new_provider_id>/tests -q`
   - Restart `:8810` and verify `GET /_plugins/health` shows the new provider `ok`, then run `python tools\cutover_gate.py`.
